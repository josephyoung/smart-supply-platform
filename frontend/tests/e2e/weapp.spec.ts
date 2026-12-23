import { test, expect, type APIRequestContext } from '@playwright/test'
import { runMini, content } from '../mini-runtime'

const headers = { 'X-Requested-With': 'SupplyConsole' }
async function sample(request: APIRequestContext) {
  const categories = await (await request.get('/admin/news-categories', { headers })).json()
  const category = categories.items.find((r: { enabled: boolean }) => r.enabled)
  const result = await request.post('/admin/news', {
    headers,
    data: {
      source_id: 'manual',
      external_id: 'manual-mini-fixture',
      source_name: '供应链周刊',
      url: null,
      title: '跨端阅读',
      cover: '/assets/vera.webp',
      published_on: '2026-12-16',
      tags: ['技术'],
      markdown: '## 速览\n\n![仓库](/assets/warehouse.webp)\n\n**芯片** & 供应链',
      visible: true,
      category_id: category.id,
    },
  })
  expect(result.ok()).toBe(true)
  const item = await result.json()
  const advantage = await request.post('/admin/company/strengths/items', {
    headers,
    data: {
      title: '跨端交付',
      markdown: '![封面](/assets/rack.webp)\n\n库存联动\n\n![运输](/assets/inspection.webp)',
    },
  })
  expect(advantage.ok()).toBe(true)
  return { item, category }
}
test('小程序产物逻辑层连接同一测试库，六页导航、查询、回退和服务', async ({ request, page }) => {
  const { item, category } = await sample(request)
  const mini = runMini(request)
  const count = (cls: string, n: number) => expect.poll(() => mini.nodes(cls).length).toBe(n)
  const appears = (s: string) => expect.poll(() => mini.text()).toContain(s)
  try {
    mini.open('/pages/market/index')
    await appears('H100 SXM')
    const origin = new URL(mini.requests[0]).origin
    const img = /^https:\/\/[^/]+$|^http:\/\/127\.0\.0\.1:8010$/
    expect(origin).toMatch(img)
    expect(mini.nodes('navItem').map(content)).toEqual(['行情', '资讯', '企业', '我的'])
    mini.fire(mini.nodes('searchInput')[0], 'input', { value: 'H100' })
    await count('model', 2)
    await page.goto('/')
    await page.getByRole('searchbox').fill('H100')
    await expect(page.locator('.model')).toHaveCount(2)
    expect(mini.nodes('model').map(content)).toEqual(await page.locator('.model').allTextContents())
    mini.scroll(440)
    await count('toTop', 1)
    mini.fire(mini.nodes('model')[0])
    await expect.poll(() => mini.navigation[0]).toBe('/pages/product/index?sku=h100')
    mini.open(mini.navigation[0])
    await count('reference', 4)
    expect(mini.requests.some((u) => u.endsWith('references'))).toBe(false)
    mini.fire(mini.nodes('refresh')[1])
    await expect.poll(() => mini.requests.at(-1)).toContain('references?region=NORTH_AMERICA')
    mini.fire(mini.nodes('zoom')[0])
    await expect.poll(() => mini.images[0]).toContain(origin + '/assets/')
    mini.pop()
    await count('model', 2)
    await expect.poll(() => mini.scrolled).toContain(440)
    mini.fire(mini.nodes('navItem')[1])
    await expect.poll(() => mini.navigation.at(-1)).toBe('/pages/news/index')
    mini.pop()
    mini.open('/pages/news/index')
    await appears(category.name)
    mini.fire(mini.nodes('choice').find((n) => content(n) === category.name)!)
    await appears('跨端阅读')
    mini.fire(mini.nodes('story').find((n) => content(n).includes('跨端阅读'))!)
    await expect.poll(() => mini.navigation.at(-1)).toBe('/pages/article/index?id=' + item.id)
    mini.open(mini.navigation.at(-1)!)
    await appears('芯片 & 供应链')
    await appears('发布时间 2026-12-16')
    expect(mini.text()).not.toContain('00:00')
    await appears('供应链周刊')
    const picture = mini.nodes('picture')[0]
    expect(picture.p4).toBe(origin + '/assets/warehouse.webp')
    const original = picture.p4
    mini.fire(picture, 'error')
    await expect.poll(() => mini.nodes('picture')[0]?.p4).not.toBe(original)
    mini.pop()
    mini.pop()
    mini.open('/pages/company/index')
    await appears('库存联动')
    const board = await (await request.get('/v1/company')).json()
    await count(
      'strengthCover',
      board.strengths.filter((row: { cover: string | null }) => row.cover).length,
    )
    expect(
      mini
        .nodes('picture')
        .map((n) => n.p4)
        .filter((src) => src?.endsWith('rack.webp')),
    ).toHaveLength(1)
    mini.pop()
    mini.open('/pages/services/index')
    await count('shortcut', 5)
    const services = (await (await request.get('/v1/services')).json()).items
    const before = mini.requests.length
    for (const action of services) {
      mini.fire(mini.nodes('shortcut').find((n) => content(n) === action.name)!)
      await appears(action.message)
      mini.fire(mini.nodes('round').find((n) => content(n) === '×')!)
      await count('notice', 0)
    }
    expect(mini.requests.length).toBe(before)
    for (const url of mini.requests) {
      expect(new URL(url).origin).toBe(origin)
      expect(new URL(url).pathname).toMatch(/^\/v1\/|^\/health\/ready$/)
    }
  } finally {
    mini.close()
  }
})
