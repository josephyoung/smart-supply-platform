import { test, expect, type Page } from '@playwright/test'

const name = '验收 X11'
const headers = { 'X-Requested-With': 'SupplyConsole' }
async function inventory(page: Page) {
  const response = await page.request.get('/admin/products', { headers, params: { q: name } })
  expect(response.status()).toBe(200)
  return (await response.json()).items[0]
}
test('第 11 个型号、两仓、独立对客价、整批 CSV 与重放', async ({ page, context }, info) => {
  await page.goto('/console/')
  const customer = await context.newPage()
  const dialog = page.getByRole('dialog').last()
  const button = (label: string) => page.getByRole('button', { name: label, exact: true })
  const save = () => dialog.getByRole('button', { name: '保存' }).click()
  await expect(page.locator('tbody tr')).toHaveCount(10)
  await page.screenshot({ path: info.outputPath('admin-1440.png') })
  await button('新增型号').click()
  await dialog.getByLabel('型号', { exact: true }).fill(name)
  await dialog.getByLabel('系列', { exact: true }).fill('验收系列')
  await dialog.getByLabel('国内仓库存').fill('0')
  await dialog.getByText('添加规格').click()
  await dialog.getByLabel('规格名称').fill('显存')
  await dialog.getByLabel('规格值').fill('96 GB')
  await save()
  const row = page.locator('tbody tr').filter({ hasText: name })
  await expect(row).toBeVisible()
  const product = await inventory(page)
  expect(product.domestic).toBe(0)
  expect(product.overseas).toBeNull()
  await customer.goto('/')
  const card = customer.locator('#model-' + product.sku)
  await expect(card).toContainText('暂无平台报价')
  await expect(card).toContainText('无货')
  await expect(card).toContainText('暂无')
  await page.getByText('汇率与数据源管理').click()
  await expect(page.locator('.modelSelect')).toContainText(name)
  await expect(page.locator('tbody tr')).toHaveCount(4)
  await expect(page.locator('tbody tr').first()).toContainText('暂无')
  await button('管理型号').click()
  await row.getByText('底价与库存').click()
  await dialog.getByLabel('今日底价（CNY）').fill('80000')
  await dialog.getByLabel('国内仓库存').fill('4')
  await dialog.getByLabel('国内仓地点').fill('深圳')
  await dialog.getByLabel('海外仓地点').fill('新加坡')
  await save()
  await expect(row).toContainText('80,000.00')
  await row.getByText('对客报价').click()
  await dialog.getByLabel('对客价（CNY）').fill('98000.25')
  await save()
  await expect(row).toContainText('98,000.25')
  await row.getByText('底价与库存').click()
  await dialog.getByLabel('今日底价（CNY）').fill('83000')
  await save()
  await expect(row).toContainText('83,000.00')
  await customer.reload()
  await expect(card).toContainText('98,000.25')
  await expect(card).not.toContainText('83,000')
  await card.click()
  await expect(customer.getByText('深圳')).toBeVisible()
  await expect(customer.getByText('新加坡')).toBeVisible()
  await expect(customer.getByText('96 GB')).toBeVisible()
  await expect(customer.locator('.primary .amount')).toHaveText('¥98,000.25')
  await expect(customer.locator('.primary .count')).toHaveText(['4', '暂无'])
  await expect(customer.getByText('计价单位')).toHaveCount(0)
  await button('批量导入').click()
  const content = dialog.getByLabel('CSV 内容')
  await dialog.getByText('使用样例').click()
  await expect(content).toHaveValue(/H100 SXM/)
  const good = '型号,今日底价,国内仓库存,海外仓库存\n' + name + ',85000.00,0,'
  await content.fill(good + '\n不存在,120,1,1')
  await dialog.getByText('预览', { exact: true }).click()
  await expect(dialog.getByText(/整批无法导入/)).toBeVisible()
  await expect(button('确认导入')).toBeDisabled()
  await content.fill(good)
  await dialog.getByText('预览', { exact: true }).click()
  await expect(dialog.getByRole('cell')).toHaveText([
    /验收 X11/,
    '83,000.00 → 85,000.00',
    '4 → 0',
    '暂无 不变',
  ])
  const before = await inventory(page)
  const ids: string[] = []
  await page.route('**/quote-imports/*/apply', async (route) => {
    ids.push(route.request().url())
    if (ids.length === 1) {
      await route.fetch()
      await route.abort('failed')
    } else await route.continue()
  })
  await button('确认导入').click()
  await expect(dialog.getByText(/复用同一批次/)).toBeVisible()
  await button('确认导入').click()
  await expect(dialog).not.toBeVisible()
  expect(ids.length).toBe(2)
  expect(ids[0]).toBe(ids[1])
  const after = await inventory(page)
  expect(after).toMatchObject({
    owner_floor_cny: '85000.00',
    domestic: 0,
    overseas: null,
    version: before.version + 1,
    platform_price_cny: '98000.25',
  })
  await row.getByText('对客报价').click()
  await button('撤销报价').click()
  await button('确认撤销').click()
  await expect(row).not.toContainText('98,000.25')
  await customer.reload()
  await expect(customer.getByText('暂无平台报价').last()).toBeVisible()
})

test('新增型号默认启用，一次保存底价、对客价和两仓，编辑停用型号保持停用', async ({
  page,
  context,
}, info) => {
  const title = '验收双价 X12'
  const dialog = page.getByRole('dialog')
  const save = () => dialog.getByRole('button', { name: '保存' }).click()
  const writes: string[] = []
  page.on('request', (r) => {
    if (r.url().includes('/admin/products') && r.method() !== 'GET') writes.push(r.method())
  })
  await page.goto('/console/')
  await page.getByRole('button', { name: '新增型号' }).click()
  await expect(dialog.getByLabel('计价单位')).toHaveCount(0)
  for (const label of ['今日底价（CNY）', '对客价（CNY）', '国内仓库存', '海外仓库存']) {
    await expect(dialog.getByLabel(label)).not.toHaveAttribute('placeholder', /.+/)
  }
  await dialog.getByLabel('型号', { exact: true }).fill(title)
  await expect(dialog.getByRole('switch')).toHaveCount(0)
  await dialog.getByLabel('系列', { exact: true }).fill('验收系列')
  await dialog.getByLabel('今日底价（CNY）').fill('83000')
  await dialog.getByLabel('国内仓库存').fill('2')
  await dialog.getByLabel('海外仓库存').fill('0')
  const price = dialog.getByLabel('对客价（CNY）')
  await price.fill('98900.123')
  await save()
  await expect(dialog.getByText(/最多两位小数/)).toBeVisible()
  expect(writes).toHaveLength(0)
  await price.fill('98900.05')
  await expect(dialog.getByText(/最多两位小数/)).toHaveCount(0)
  await page.screenshot({ path: info.outputPath('product-new.png') })
  const created = page.waitForResponse(
    (r) => r.url().endsWith('/admin/products') && r.request().method() === 'POST',
  )
  await save()
  const response = await created
  expect(response.request().postDataJSON()).toMatchObject({
    active: true,
    owner_floor_cny: '83000.00',
    platform_price_cny: '98900.05',
    domestic: 2,
    overseas: 0,
  })
  const { sku } = await response.json()
  const row = page.locator('tbody tr').filter({ hasText: title })
  await expect(row).toContainText('83,000.00')
  await expect(row).toContainText('98,900.05')
  expect(writes).toEqual(['POST'])
  const client = await context.newPage()
  await client.goto('/')
  const card = client.locator('#model-' + sku)
  await expect(card).not.toContainText('83,000')
  await expect(card.locator('.amount')).toHaveText('¥98,900.05 / 台')
  await card.click()
  await expect(client.locator('.primary .amount')).toHaveText('¥98,900.05')
  await expect(client.locator('.primary .count')).toHaveText(['2', '无货'])
  await expect(client.getByText('产品规格')).toHaveCount(0)
  await row.getByRole('button', { name: '停用' }).click()
  await dialog.getByRole('button', { name: '停用' }).click()
  await expect(row.getByRole('button', { name: '启用' })).toBeVisible()
  await row.getByRole('button', { name: '编辑' }).click()
  await dialog.getByLabel('简介').fill('暂时停供')
  await save()
  await expect(dialog).not.toBeVisible()
  const saved = await (await page.request.get('/admin/products/' + sku, { headers })).json()
  expect(saved).toMatchObject({ active: false, intro: '暂时停供', platform_price_cny: '98900.05' })
})

test('修改汇率重算，手动覆盖，查价预览与正式任务，切回自动后使用采集结果', async ({
  page,
  context,
}) => {
  const url = '/admin/products/h100'
  const item = await (await page.request.get(url, { headers })).json()
  const update = await page.request.patch(url, {
    headers,
    data: { expected_version: item.version, domestic: 6, overseas: 0 },
  })
  expect(update.status()).toBe(200)
  await page.goto('/console/#rates')
  const client = await context.newPage()
  const dialog = page.getByRole('dialog').last()
  const save = () => dialog.getByRole('button', { name: '保存' }).click()
  const editFx = async (rate: string) => {
    await page.getByRole('button', { name: '编辑', exact: true }).click()
    await dialog.getByRole('textbox').fill(rate)
    await save()
    await expect(page.locator('.activeRate')).toContainText(rate)
  }
  await editFx('7.1200')
  await page.getByText('手动录入').click()
  for (const [region, value] of [
    ['中国大陆', '23600'],
    ['北美', '23900'],
    ['欧洲', '24400'],
  ]) {
    await dialog.getByRole('textbox', { name: region + '参考价' }).fill(value)
  }
  await save()
  const north = page.locator('tbody tr').filter({ hasText: '北美' })
  await expect(north).toContainText('170,168.00')
  await client.goto('/')
  await expect(client.locator('#model-h100')).toContainText('$23,600.00 起')
  await client.locator('#model-h100').click()
  await expect(client.getByText('¥170,168.00')).toBeVisible()
  const stock = client.locator('.primary .stocks .count')
  const expectedStock = ['6', '无货']
  await expect(stock).toHaveText(expectedStock)
  await editFx('7.0000')
  await expect(north).toContainText('167,300.00')
  await client.reload()
  await expect(client.getByText('¥167,300.00')).toBeVisible()
  await expect(client.getByText('$23,900.00')).toBeVisible()
  await expect(stock).toHaveText(expectedStock)
  await expect(page.getByText('录入交叉汇率')).toHaveCount(0)
  await page.getByRole('button', { name: '记录', exact: true }).click()
  const chart = dialog.getByRole('img', { name: '美元兑人民币汇率曲线' })
  await expect(chart.locator('circle')).toHaveCount(2)
  for (const label of ['按月', '按年', '按日']) {
    await dialog.getByText(label, { exact: true }).click()
    await expect(chart.locator('circle')).toHaveCount(label === '按日' ? 2 : 1)
    await expect(dialog.getByRole('cell', { name: '7.0000' })).toBeVisible()
  }
  await expect(dialog.getByRole('cell', { name: '7.1200' })).toBeVisible()
  await page.keyboard.press('Escape')
  await page.getByRole('tab', { name: '区域管理' }).click()
  await page.getByText('编辑区域').click()
  await dialog.getByRole('textbox', { name: '北美采集要求' }).fill('验证北美单模块报价')
  await save()
  await expect(north).toContainText('验证北美单模块报价')
  await page.getByRole('tab', { name: '全球参考价' }).click()
  for (const formal of [false, true]) {
    await page.getByRole('link', { name: '采集中心' }).click()
    await page.getByRole('button', { name: '立即采集 · 北美' }).click()
    await expect(dialog.getByText(/H100 SXM.*h100/).first()).toBeVisible()
    if (!formal) await dialog.getByText('仅预览', { exact: true }).click()
    await dialog.getByRole('button', { name: formal ? '确认正式采集' : '开始预览' }).click()
    await expect(dialog).not.toBeVisible()
    await expect(page.getByText(/采集进度 1 \/ 1/)).toBeVisible({ timeout: 15000 })
    await page.getByRole('link', { name: '汇率与数据源管理' }).click()
    await expect(north).toContainText('23,900.00')
    const history = await page.request.get('/admin/products/h100/references/NORTH_AMERICA/history', {
      headers,
    })
    expect(await history.json()).toHaveLength(formal ? 1 : 0)
  }
  await north.getByText('报价历史').click()
  await expect(dialog.getByText('已报价', { exact: true })).toBeVisible()
  await page.keyboard.press('Escape')
  await page.getByText('手动录入').click()
  await dialog.getByRole('combobox', { name: '北美采用方式' }).click()
  await page.locator('.ant-select-item-option').filter({ hasText: '自动' }).click()
  await save()
  await expect(north).toContainText('22,100.00')
  await client.reload()
  await expect(client.getByText('$22,100.00')).toBeVisible()
  await page.getByRole('link', { name: '采集中心' }).click()
  await page.locator('tbody tr').filter({ hasText: '北美' }).getByText('记录', { exact: true }).click()
  await expect(page.getByText('已完成', { exact: true })).toHaveCount(2)
  await expect(page.getByText('USD 22,100.00')).toHaveCount(2)
})
