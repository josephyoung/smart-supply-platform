import { test, expect, type Page } from '@playwright/test'

const headers = { 'X-Requested-With': 'SupplyConsole' }
async function create(page: Page, sku: string) {
  const res = await page.request.post('/admin/products', {
    headers,
    data: {
      sku,
      name: sku,
      series: '并发测试',
      domestic: 0,
      overseas: 1,
      domestic_location: '深圳',
      owner_floor_cny: '1000.00',
    },
  })
  expect(res.status()).toBe(201)
  return res.json()
}
test('商品并发冲突保留输入，改名只交改动字段，参考价沿用原 SKU，停用后客户不可读', async ({
  page,
  context,
}) => {
  const sku = 'QA-SXM'
  const current = await create(page, sku)
  const url = '/admin/products/' + sku
  const { request } = page
  const locked = await request.patch(url + '/references', {
    headers,
    data: {
      changes: {
        NORTH_AMERICA: { mode: 'manual', value: '1350.99', expected_version: 0 },
      },
    },
  })
  expect(locked.status()).toBe(200)
  await page.goto('/console/')
  const dialog = page.getByRole('dialog')
  const name = 'QA-改名'
  const row = (title: string) => page.locator('tbody tr').filter({ hasText: title })
  await row(sku).getByText('编辑').click()
  await dialog.getByLabel('型号', { exact: true }).fill(name)
  const latest = await request.patch(url, {
    headers,
    data: {
      expected_version: current.version,
      domestic: 9,
      domestic_location: '苏州',
      intro: '来自另一窗口',
    },
  })
  expect(latest.status()).toBe(200)
  const save = dialog.getByRole('button', { name: '保存' })
  await save.click()
  await expect(dialog.getByText(/版本已更新/)).toBeVisible()
  await expect(dialog.getByText(/国内仓 9/)).toBeVisible()
  await expect(dialog.getByLabel('型号', { exact: true })).toHaveValue(name)
  const patch = page.waitForRequest((r) => r.method() === 'PATCH' && r.url().endsWith(url))
  await save.click()
  expect((await patch).postDataJSON()).toEqual({ expected_version: current.version + 1, name })
  await expect(dialog).not.toBeVisible()
  const after = await (await request.get(url, { headers })).json()
  expect(after).toMatchObject({
    name,
    sku,
    domestic: 9,
    domestic_location: '苏州',
    intro: '来自另一窗口',
  })
  const customer = await context.newPage()
  await customer.goto('/#/pages/product/index?sku=' + sku)
  await expect(customer.getByText('$1,350.99')).toBeVisible()
  await expect(customer.locator('.copy .h1').filter({ hasText: name })).toBeVisible()
  await row(name).getByText('停用').click()
  await dialog.getByRole('button', { name: '停用' }).click()
  await expect(row(name).getByText('启用')).toBeVisible()
  await customer.reload()
  await expect(customer.getByText('该型号已下架或不存在')).toBeVisible()
  await customer.getByRole('button', { name: '返回行情' }).click()
  await expect(customer.locator('.model').first()).toBeVisible()
  await expect(customer.locator('#model-' + sku)).toHaveCount(0)
  await page.getByText('汇率与数据源管理').click()
  await expect(page.locator('.modelSelect')).not.toContainText(name)
  await page.locator('#model').fill(name)
  await expect(page.locator('.ant-select-dropdown .ant-empty-description')).toBeVisible()
})

test('CSV 本地文件大小写精确匹配，冲突后逐字段核对新旧值，更改文本后废弃原预览', async ({
  page,
}, info) => {
  const sku = 'QA-CSV'
  const row = await create(page, sku)
  await page.goto('/console/')
  await page.getByRole('button', { name: '批量导入' }).click()
  const dialog = page.getByRole('dialog')
  const read = (name: string) =>
    dialog.locator('input[type=file]').setInputFiles({
      name: '报价.csv',
      mimeType: 'text/csv',
      buffer: Buffer.from('型号,今日底价,国内仓库存,海外仓库存\n' + name + ',2200,,0'),
    })
  const apply = dialog.getByRole('button', { name: '确认导入' })
  await read('qa-csv')
  await expect(dialog.getByText(/整批无法导入/)).toBeVisible()
  await expect(apply).toBeDisabled()
  await read(sku)
  await expect(apply).toBeEnabled()
  expect(
    (
      await page.request.patch('/admin/products/' + sku, {
        headers,
        data: { expected_version: row.version, domestic: 12 },
      })
    ).status(),
  ).toBe(200)
  await apply.click()
  await expect(dialog.getByText(/原批次不可用/)).toBeVisible()
  await expect(apply).toBeDisabled()
  await dialog.getByText('预览', { exact: true }).click()
  await expect(dialog.getByRole('columnheader')).toHaveText([
    '型号',
    '今日底价（CNY）',
    '国内仓库存',
    '海外仓库存',
  ])
  await expect(dialog.getByRole('cell')).toHaveText([
    /QA-CSV/,
    '1,000.00 → 2,200.00',
    '12 → 暂无',
    '1 → 0',
  ])
  await expect(apply).toBeEnabled()
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('import-desktop.png') })
  await page.setViewportSize({ width: 390, height: 844 })
  const card = dialog.getByRole('article')
  await expect(card.locator('dt')).toHaveText(['今日底价（CNY）', '国内仓库存', '海外仓库存'])
  await expect(card.locator('dd')).toHaveText(['1,000.00 → 2,200.00', '12 → 暂无', '1 → 0'])
  await page.screenshot({ path: info.outputPath('import-phone.png') })
  await expect(apply).toBeEnabled()
  await dialog.getByLabel('CSV 内容').fill('型号,今日底价,国内仓库存,海外仓库存\nQA-CSV,1000,12,2')
  await expect(apply).toBeDisabled()
  await expect(card).toHaveCount(0)
  await dialog.getByRole('button', { name: '预览' }).click()
  await expect(card.locator('dd')).toHaveText(['1,000.00 不变', '12 不变', '1 → 2'])
})
