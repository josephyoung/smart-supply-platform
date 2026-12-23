import test from 'node:test'
import assert from 'node:assert/strict'
import { money, amount, inventory, minimum, beijing } from '../shared/format'

test('十进制金额不经过浮点，缺失、零和多区最低价分别显示', () => {
  assert.equal(money('9007199254740999.12', '¥'), '¥9,007,199,254,740,999.12')
  assert.equal(money('0.00', '$'), '$0.00')
  assert.equal(money(null), '暂无')
  assert.equal(amount('000.2'), '0.20')
  assert.equal(amount('100'), '100.00')
  for (const invalid of ['1.234', '-1', '1e3', '1a', '']) assert.throws(() => amount(invalid))
  assert.equal(inventory(null, '台'), '暂无')
  assert.equal(inventory(0, '台'), '无货')
  assert.equal(inventory(2), '2')
  assert.equal(inventory(2, '片'), '2 片')
  const card = { global_reference_min_usd: '23600.00', starting_at: true, reference_count: 3 }
  assert.equal(minimum(card), '$23,600.00 起')
  assert.equal(minimum({ ...card, reference_count: 1 }), '$23,600.00 起')
  assert.equal(minimum({ ...card, starting_at: false }), '$23,600.00')
  assert.equal(minimum({ ...card, reference_count: 0, global_reference_min_usd: null }), '暂无')
  assert.equal(beijing('2026-12-16T20:10:22Z'), '2026-12-17 04:10')
  assert.equal(beijing(null), '暂无')
})

import { filters, defaults, stockAndOrder } from '../customer/src/market'
test('移除、清空搜索和弹窗重置只影响指定条件，清除全部恢复首批', () => {
  const current = { q: 'H100', series: 'Hopper', stock: 'domestic', order: 'desc' } as const
  assert.deepEqual(filters(current, { remove: 'series' }), { ...current, series: '' })
  assert.deepEqual(filters(current, { remove: 'q' }), { ...current, q: '' })
  assert.deepEqual(filters(current, { patch: stockAndOrder }), {
    ...current,
    stock: 'all',
    order: 'default',
  })
  assert.deepEqual(filters(current, { clear: true }), defaults)
})

import {
  priceRange,
  publicationText,
  visibleQuote,
  quoteNeedsRefresh,
  refreshText,
} from '../shared/format'
import type { Models } from '../shared/http'
test('区间价不损失精度，日期不跨日，精确时刻按北京显示', () => {
  assert.equal(priceRange('0', '9007199254740998.345', '$'), '$0.00 – $9,007,199,254,740,998.345')
  assert.equal(priceRange(null, '10'), '暂无')
  assert.equal(
    minimum({ global_reference_min_usd: '0', reference_count: 1, starting_at: false }),
    '$0.00',
  )
  assert.equal(publicationText({ published_on: '2026-12-16' }), '2026-12-16')
  assert.equal(
    publicationText({ published_at: '2026-12-16T20:30:00Z' }),
    '2026-12-17 04:30（北京时间）',
  )
  assert.equal(publicationText({}), '来源未注明发布时间')
})
test('旧服务仅在自动过期且主金额为空时回退，刷新结果与报价有效期独立', () => {
  const r = {
    mode: 'auto',
    status: 'expired',
    last_verified: { reference_usd: '10.00' },
  } as Models['Reference']
  assert.equal(visibleQuote(r).reference_usd, '10.00')
  assert.equal(visibleQuote({ ...r, mode: 'clear' }).reference_usd, undefined)
  assert.equal(visibleQuote({ ...r, reference_usd: '0' }).reference_usd, '0')
  const fresh = { ...r, status: 'fresh', needs_refresh: true, refresh_status: 'missing' } as const
  assert.ok(quoteNeedsRefresh(fresh))
  assert.equal(refreshText(fresh), '本次未查到新价')
})
