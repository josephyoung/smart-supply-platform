import { test, expect, type Page } from '@playwright/test'

async function fits(page: Page) {
  await expect
    .poll(() =>
      page.evaluate(() => {
        const boxes = [
          document.documentElement,
          ...document.querySelectorAll<HTMLElement>(
            '.ant-modal-body,.record,.sheet,.screen,.workspace',
          ),
        ]
        return boxes.flatMap((el) =>
          el.scrollWidth - el.clientWidth > 1
            ? [el.className + ' ' + el.scrollWidth + ' > ' + el.clientWidth]
            : [],
        )
      }),
    )
    .toEqual([])
}

test('手机导航、滚动位置与顶部、详情放大、移除单项、弹窗重置与桌面导航', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 720 })
  await page.goto('/')
  const items = page.locator('.model')
  await expect(items).toHaveCount(10)
  const nav = page.locator('.nav')
  await expect(nav.locator('button')).toHaveText(['行情', '资讯', '企业', '我的'])
  expect(await nav.evaluate((el) => el.getBoundingClientRect().bottom)).toBeCloseTo(720, 0)
  await fits(page)
  const last = items.last()
  const id = await last.getAttribute('id')
  await last.scrollIntoViewIfNeeded()
  const toTop = page.getByRole('button', { name: '返回顶部' })
  await expect(toTop).toBeVisible()
  const before = await last.evaluate((el) => el.getBoundingClientRect().top)
  const detail = page.waitForResponse((r) => r.url().includes('/v1/products/' + id?.slice(6)))
  await last.click()
  await detail
  await expect(page.locator('.reference')).toHaveCount(4)
  await fits(page)
  await page.locator('.productPhoto .zoom').click()
  await expect(page.locator('.viewer .picture')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.locator('.viewer')).not.toBeVisible()
  const updated = page.waitForResponse((r) => r.url().includes('/v1/products?'))
  await page.getByRole('button', { name: '返回', exact: true }).click()
  await updated
  await expect(last).toBeFocused()
  await expect.poll(() => last.evaluate((el) => el.getBoundingClientRect().top)).toBeCloseTo(before, 0)
  await toTop.click()
  await expect(toTop).not.toBeVisible()
  await expect
    .poll(() => page.locator('.header').evaluate((el) => el.getBoundingClientRect().top))
    .toBeCloseTo(0, 0)
  const choose = (name: string) => page.getByRole('button', { name, exact: true }).click()
  await choose('Hopper')
  await choose('筛选')
  await choose('国内仓有货')
  await choose('价格从低到高')
  await choose('确定')
  await expect(page.locator('.picked')).toHaveCount(3)
  await choose('清除国内仓有货')
  await expect(page.locator('.picked')).toHaveCount(2)
  await choose('筛选')
  await choose('重置')
  await choose('确定')
  await expect(page.locator('.picked')).toHaveText(['Hopper'])
  await expect(items).toHaveCount(4)
  await page.setViewportSize({ width: 1440, height: 950 })
  await expect.poll(() => nav.evaluate((el) => el.getBoundingClientRect().top)).toBeLessThan(30)
  await fits(page)
})

test('管理端桌面、平板与手机布局、键盘取消、长文本表单', async ({ page }, info) => {
  await page.goto('/console/')
  const dialog = page.getByRole('dialog')
  const btn = (name: string) => page.getByRole('button', { name, exact: true })
  const link = (name: string) => page.getByRole('link', { name, exact: true }).click()
  const tab = (name: string) => page.getByRole('tab', { name, exact: true }).click()
  const close = async () => {
    await page.keyboard.press('Escape')
    await expect(dialog).not.toBeVisible()
  }
  for (const width of [1440, 1280, 760, 390, 320]) {
    await page.setViewportSize({ width, height: 844 })
    await expect(width > 760 ? page.locator('table') : page.locator('.record').first()).toBeVisible()
    await fits(page)
    if (width === 390 || width === 1280)
      await page.screenshot({ path: info.outputPath('admin-' + width + '.png') })
  }
  await btn('新增型号').focus()
  await page.keyboard.press('Enter')
  await dialog.getByLabel('型号', { exact: true }).fill('极长的型号' + 'A'.repeat(230))
  await dialog.getByLabel('简介').fill('企业供货能力说明'.repeat(150))
  await fits(page)
  await close()
  await btn('批量导入').click()
  await btn('使用样例').click()
  await btn('预览').click()
  await expect(dialog.locator('.record').first()).toBeVisible()
  await fits(page)
  await close()
  await page.setViewportSize({ width: 390, height: 844 })
  await link('汇率与数据源管理')
  await expect(page.locator('.record')).toHaveCount(4)
  await fits(page)
  await btn('手动录入').click()
  await expect(dialog).toBeVisible()
  await fits(page)
  await close()
  await tab('区域管理')
  await btn('编辑区域').click()
  await expect(dialog).toBeVisible()
  await fits(page)
  await close()
  await link('采集中心')
  await expect(page.getByRole('tab')).toHaveCount(2)
  await expect(btn('立即采集 · 美元兑人民币')).toBeVisible()
  await fits(page)
  await page.screenshot({ path: info.outputPath('center-phone.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 1366, height: 900 })
  await fits(page)
  await page.screenshot({ path: info.outputPath('center-desktop.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 390, height: 844 })
  await btn('立即采集 · 美元兑人民币').click()
  await expect(dialog).toBeVisible()
  await fits(page)
  await close()
  await tab('执行记录')
  await fits(page)
  await link('资讯管理')
  await btn('新增资讯').click()
  await dialog.getByLabel('标题', { exact: true }).fill('国内仓储动态')
  await dialog.getByLabel('原文链接').fill('https://example.org/' + 'a'.repeat(300))
  await fits(page)
  await page.screenshot({ path: info.outputPath('news-new-phone.png'), animations: 'disabled' })
  await page.setViewportSize({ width: 320, height: 720 })
  await dialog
    .getByRole('textbox', { name: 'Markdown 原文' })
    .fill('## 正文\n\n本周仓储动态\n\n![仓库](/assets/warehouse.webp)')
  await expect(dialog.locator('.preview img')).toBeVisible()
  await fits(page)
  await close()
  await page.setViewportSize({ width: 390, height: 844 })
  await tab('资讯分类')
  await expect(page.locator('.record').first()).toBeVisible()
  await fits(page)
  await tab('资讯来源')
  await fits(page)
  await link('企业看板')
  await btn('新增活动').click()
  await dialog.getByRole('textbox', { name: 'Markdown 原文' }).fill('长文测试\n\n' + 'A'.repeat(500))
  await expect(dialog.locator('.preview')).toContainText('长文测试')
  await fits(page)
  await page.screenshot({ path: info.outputPath('company-editor.png') })
  await close()
})

test('后台工具栏在桌面和手机上保持相关操作同行', async ({ page }) => {
  const sameLine = async (selector: string) => {
    const centers = await page.locator(selector).evaluateAll((items) =>
      items.map((item) => {
        const box = item.getBoundingClientRect()
        return box.top + box.height / 2
      }),
    )
    expect(centers.length).toBeGreaterThan(1)
    expect(Math.max(...centers) - Math.min(...centers)).toBeLessThan(2)
  }
  await page.setViewportSize({ width: 1024, height: 850 })
  await page.goto('/console/#collection')
  await page.getByRole('tab', { name: '执行记录' }).click()
  await expect(page.getByRole('button', { name: '刷新', exact: true })).toBeVisible()
  await sameLine('.kindFilter button, .runFilters > *')
  await fits(page)
  await page.getByRole('link', { name: '商品与报价管理' }).click()
  await expect(page.locator('tbody .actions').first()).toBeVisible()
  await sameLine('tbody tr:first-child .actions button')
  await fits(page)
  await page.setViewportSize({ width: 390, height: 850 })
  await page.getByRole('link', { name: '汇率与数据源管理' }).click()
  await expect(page.getByRole('button', { name: '手动录入' })).toBeVisible()
  await sameLine('.referenceTools button')
  await page.getByRole('link', { name: '资讯管理' }).click()
  await expect(page.getByRole('button', { name: '新增资讯' })).toBeVisible()
  await sameLine('.newsFilters button')
  await fits(page)
})
