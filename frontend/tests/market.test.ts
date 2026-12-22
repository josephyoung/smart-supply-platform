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
  assert.equal(minimum({ ...card, reference_count: 1 }), '$23,600.00')
  assert.equal(minimum({ ...card, reference_count: 0 }), '暂无')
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
