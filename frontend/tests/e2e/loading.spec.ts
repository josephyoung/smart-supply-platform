import { test, expect, type Page, type Route } from '@playwright/test'

// 等到请求发出后再检查按钮，完成检查才放行响应，避免依赖接口速度。
async function pending(
  page: Page,
  path: string,
  label: string,
  trigger?: () => Promise<void>,
  check?: () => Promise<void>,
) {
  const modal = page.getByRole('dialog').last()
  const button = modal.getByRole('button', { name: label, exact: true })
  let release!: () => void
  const hold = new Promise<void>((resolve) => {
    release = resolve
  })
  let count = 0
  let sent: Promise<void> | undefined
  const handle = (route: Route) => {
    count++
    sent = hold.then(() => route.continue())
    return sent
  }
  const pattern = '**/admin/' + path
  await page.route(pattern, handle)
  try {
    if (trigger) await trigger()
    else await button.click()
    await expect.poll(() => count).toBe(1)
    await expect(button).toHaveAttribute('aria-busy', 'true')
    await expect(button.locator('.anticon-loading')).toBeVisible()
    await expect(button).toBeDisabled()
    await button.evaluate((el: HTMLButtonElement) => el.click())
    await check?.()
    expect(count).toBe(1)
  } finally {
    release()
    await sent
    await page.unroute(pattern, handle)
  }
  await expect(modal.locator('button[aria-busy=true]')).toHaveCount(0)
}

test('新增、编辑和删除等待响应时按钮转圈，拦截连点、取消和 Esc', async ({ page }, info) => {
  await page.goto('/console/#company')
  const modal = page.getByRole('dialog')
  const title = modal.getByLabel('标题')
  const row = page.locator('.companyRow').filter({ hasText: '慢请求测试' })
  const locked = async () => {
    await expect(modal.getByRole('button', { name: '取消' })).toBeDisabled()
    await page.keyboard.press('Escape')
    await expect(modal).toBeVisible()
  }
  await page.getByRole('button', { name: '新增资质' }).click()
  await title.fill('慢请求测试')
  await modal.getByLabel('Markdown 原文').fill('用于验证保存状态。')
  await expect(modal.locator('.preview')).toContainText('用于验证保存状态。')
  await pending(page, 'company/credentials/items', '保存', undefined, async () => {
    await locked()
    await expect(title).toBeDisabled()
    await expect(modal.getByRole('button', { name: '上传图片' })).toBeDisabled()
    await expect(modal.getByRole('button', { name: '导入 Markdown' })).toBeDisabled()
    await page.screenshot({ path: info.outputPath('saving.png'), animations: 'disabled' })
  })
  await row.getByRole('button', { name: '编辑' }).click()
  await title.fill('慢请求测试（已编辑）')
  await pending(page, 'company/credentials/items/*', '保存', undefined, locked)
  await expect(row).toContainText('已编辑')
  await row.getByRole('button', { name: '删除' }).click()
  await expect(modal.getByRole('button', { name: '确认删除' })).toBeEnabled()
  await pending(page, 'company/credentials/items/*', '确认删除', undefined, locked)
  await expect(row).toHaveCount(0)
})

test('图文导入和上传等待期间仅操作按钮转圈，暂停保存，完成后恢复', async ({ page }) => {
  await page.goto('/console/#news')
  await page.getByRole('button', { name: '新增资讯' }).click()
  const modal = page.getByRole('dialog')
  const save = modal.getByRole('button', { name: '保存' })
  const busy = async () => {
    await expect(save).toBeDisabled()
    await expect(modal.locator('button[aria-busy=true]')).toHaveCount(1)
  }
  await pending(
    page,
    'markdown/import',
    '导入 Markdown',
    () =>
      modal.locator('input[accept*=".md"]').setInputFiles({
        name: '示例.md',
        mimeType: 'text/markdown',
        buffer: Buffer.from('手动导入示例'),
      }),
    busy,
  )
  await expect(modal.getByLabel('Markdown 原文')).toHaveValue('手动导入示例')
  await expect(save).toBeEnabled()
  await pending(
    page,
    'media',
    '上传图片',
    () => modal.locator('input[accept*="image"]').setInputFiles('../agent-backend/assets/rack.webp'),
    busy,
  )
  await expect(modal.getByLabel('Markdown 原文')).toHaveValue(/\/media\//)
  await expect(save).toBeEnabled()
  await modal.getByRole('button', { name: '取消' }).click()
  await page.getByRole('link', { name: '商品与报价管理' }).click()
  await page.getByRole('button', { name: '新增型号' }).click()
  await pending(
    page,
    'media',
    '上传图片',
    () =>
      modal.locator('input[accept*="image"]').setInputFiles('../agent-backend/assets/warehouse.webp'),
    busy,
  )
  await expect(modal.getByLabel('产品图片')).toHaveValue(/^\/media\//)
  await expect(save).toBeEnabled()
})

test('CSV 样例、文件和文本预览分别显示按钮等待状态', async ({ page }) => {
  await page.goto('/console/')
  await page.getByRole('button', { name: '批量导入' }).click()
  const modal = page.getByRole('dialog')
  const apply = modal.getByRole('button', { name: '确认导入' })
  const busy = async () => {
    await expect(apply).toBeDisabled()
    await expect(modal.locator('button[aria-busy=true]')).toHaveCount(1)
  }
  await pending(page, 'quote-imports/sample', '使用样例', undefined, busy)
  await expect(modal.getByLabel('CSV 内容')).toHaveValue(/H100 SXM/)
  await pending(page, 'quote-imports/preview', '预览', undefined, busy)
  await expect(apply).toBeEnabled()
  await pending(
    page,
    'quote-imports/file',
    '选择 CSV 文件',
    () =>
      modal.locator('input[type=file]').setInputFiles({
        name: '报价.csv',
        mimeType: 'text/csv',
        buffer: Buffer.from('型号,今日底价,国内仓库存,海外仓库存\nH100 SXM,2200,,0'),
      }),
    busy,
  )
  await expect(apply).toBeEnabled()
})
