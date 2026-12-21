import test from 'node:test'
import assert from 'node:assert/strict'
import { ApiError } from '../shared/http'
import { applicable, needsPreview, quoteValue } from '../admin/src/products/imports'
const preview = { can_apply: true, id: 'batch1', changes: [{ line: 2 }], errors: [] }
test('整批有效且持有 ID 才能应用，中断复用，过期、版本冲突和编辑必须重新预览', () => {
  assert.equal(applicable(preview, 'a', 'a'), 'batch1')
  assert.equal(applicable(preview, 'a', 'b'), null)
  assert.equal(applicable({ ...preview, id: null }, 'a', 'a'), null)
  assert.equal(applicable({ ...preview, can_apply: false }, 'a', 'a'), null)
  assert.equal(applicable({ ...preview, errors: [{ line: 3 }] }, 'a', 'a'), null)
  assert.equal(needsPreview(new ApiError(0)), false)
  assert.equal(needsPreview(new ApiError(409, 'stale_version')), true)
  assert.equal(needsPreview(new ApiError(409, 'preview_expired')), true)
})

test('按字段比较底价和两仓，价格精度一致，零库存和未知可区分', () => {
  const values = { owner_floor_cny: '120', domestic: 0, overseas: null }
  assert.equal(quoteValue(values, 'owner_floor_cny'), '120.00')
  assert.equal(quoteValue(values, 'domestic'), '0')
  assert.equal(quoteValue(values, 'overseas'), '暂无')
  assert.equal(quoteValue({ ...values, owner_floor_cny: null }, 'owner_floor_cny'), '暂无')
})
