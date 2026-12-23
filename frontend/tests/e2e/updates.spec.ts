import { test, expect } from '@playwright/test'
import { runMini } from '../mini-runtime'
const headers = { 'X-Requested-With': 'SupplyConsole' }
test('动态区域的预览、正式区间价、过期保留、改名排序和归档恢复', async ({ page, context, request }) => {
  await page.goto('/console/#rates')
  const dialog = page.getByRole('dialog').last()
  const tab = (name: string) => page.getByRole('tab', { name }).click()
  const click = (name: string) => page.getByRole('button', { name, exact: true }).click()
  const save = () => dialog.getByRole('button', { name: '保存' }).click()
  await tab('抓取规则')
  await click('新增区域')
  await dialog.getByLabel('区域 ID').fill('TEST5')
  await dialog.getByLabel('区域名').fill('第五区')
  await dialog.getByLabel('排序').fill('-10')
  await dialog.getByLabel('启用区域').click()
  await dialog.getByLabel('抓取指令').fill('验收区间')
  await save()
  const row = page.locator('tbody tr').filter({ hasText: '第五区' })
  await expect(row).toBeVisible()
  await tab('全球参考价')
  for (const preview of [true, false]) {
    await click('采集参考价')
    await expect(dialog).toContainText('第五区')
    await dialog.getByLabel('临时提示词').fill('仅测试')
    if (!preview) await dialog.getByText('正式采集', { exact: true }).click()
    const sent = page.waitForRequest((r) => r.url().endsWith('/admin/market-runs'))
    await click(preview ? '开始预览' : '确认正式采集')
    expect((await sent).postDataJSON()).toEqual({
      sku: 'h100',
      region: 'TEST5',
      preview,
      ...(preview ? { prompt_override: '仅测试' } : {}),
    })
    await expect(page.getByText(/采集进度 1 \/ 1/)).toBeVisible({ timeout: 14000 })
    if (preview) await expect(row).not.toContainText('12,100')
  }
  await expect(row).toContainText('待更新')
  const client = await context.newPage()
  await client.goto('/')
  await expect(client.locator('#model-h100')).toContainText('$12,100.00 起')
  await expect(client.locator('#model-h100')).toContainText('待更新')
  await client.locator('#model-h100').click()
  const ref = client.locator('.reference').filter({ hasText: '第五区' })
  await expect(ref).toContainText('$12,100.00 – $23,100.00')
  await expect(ref).toContainText('待更新')
  const refresh = client.getByRole('button', { name: '刷新第五区参考价' })
  await refresh.click()
  await expect(ref).toContainText('采集 20')
  await client.route('**/references?region=TEST5', (r) => r.abort())
  await refresh.click()
  await expect(ref).toContainText('刷新失败')
  await expect(ref).toContainText('$23,100.00')
  const mini = runMini(request)
  try {
    mini.open('/pages/market/index')
    await expect.poll(() => mini.text()).toContain('$12,100.00 起')
    expect(mini.text()).toContain('待更新')
    mini.open('/pages/product/index?sku=h100')
    await expect.poll(() => mini.text()).toContain('第五区')
    expect(mini.text()).toContain('待更新')
    expect(mini.text()).toContain('$23,100.00')
    mini.fire(mini.nodes('refresh')[0])
    await expect.poll(() => mini.requests.at(-1)).toContain('region=TEST5')
  } finally {
    mini.close()
  }
  await tab('抓取规则')
  await click('编辑规则')
  await dialog.getByLabel('第五区抓取指令').fill('验收无价')
  await save()
  await expect(row).toContainText('验收无价')
  await tab('全球参考价')
  await click('采集参考价')
  await dialog.getByText('正式采集', { exact: true }).click()
  await click('确认正式采集')
  await expect(row).toContainText('本次未查到新价', { timeout: 14000 })
  await expect(row).toContainText('12,100.00')
  await tab('抓取规则')
  await click('编辑规则')
  await dialog.getByLabel('第五区区域名').fill('新市场')
  await dialog.getByLabel('第五区排序').fill('100')
  await save()
  const renamed = page.locator('tbody tr').filter({ hasText: '新市场' })
  await expect(renamed).toContainText('100')
  await renamed.getByText('归档').click()
  await click('确认归档')
  await expect(renamed).toHaveCount(0)
  await click('恢复')
  await click('确认恢复')
  await expect(renamed).toContainText('停用')
  await renamed.getByText('归档').click()
  await click('确认归档')
  await expect(renamed).toHaveCount(0)
})
test('汇率计划、正式查汇、运行状态、配置冲突和模块提示词', async ({ page, request }) => {
  await page.goto('/console/#rates')
  const click = (name: string) => page.getByRole('button', { name, exact: true }).last().click()
  const dialog = page.getByRole('dialog').last()
  await click('定时配置')
  await dialog.getByLabel('重试间隔').fill('137')
  await dialog.getByLabel('重试次数').fill('0')
  await click('保存')
  await expect(dialog).not.toBeVisible()
  expect(await (await request.get('/admin/fx-schedule', { headers })).json()).toMatchObject({
    retry_minutes: 137,
    max_retries: 0,
  })
  await click('采集汇率')
  await dialog.getByText('正式采集', { exact: true }).click()
  await click('确认正式采集')
  await expect(page.getByText(/采集进度 1 \/ 1/)).toBeVisible({ timeout: 14000 })
  await page.getByRole('tab', { name: '采集任务' }).click()
  await expect(page.locator('tbody tr').filter({ hasText: '汇率 ·' }).first()).toContainText('7.1234')
  await click('采集设置与运行状态')
  await expect(dialog).toContainText('无近期心跳')
  await expect(dialog).toContainText('未计量任务')
  await click('编辑设置')
  const budget = dialog.getByLabel('每批 Token')
  await budget.fill('23456')
  const url = '/admin/collection-settings'
  const original = await (await request.get(url, { headers })).json()
  expect(
    (
      await request.patch(url, {
        headers,
        data: { expected_version: original.version, token_budget: 12345 },
      })
    ).ok(),
  ).toBeTruthy()
  await click('保存')
  await expect(dialog).toContainText('12345')
  await expect(budget).toHaveValue('23456')
  await click('保存')
  await expect(dialog).toContainText('23456')
  await dialog.getByText(/汇率指令 v/).click()
  await dialog.getByLabel('模块指令').fill('核实来源日期')
  await click('保存')
  await expect
    .poll(
      async () =>
        (await (await request.get('/admin/agent-prompts/fx', { headers })).json()).instruction,
    )
    .toBe('核实来源日期')
})
