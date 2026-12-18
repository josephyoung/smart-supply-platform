import assert from 'node:assert/strict'
import { test } from 'node:test'
import { candidates, mediaUrl } from '../customer/src/media'

test('微信补全媒体源，封面和正文按各自顺序去重回退，拒绝外站及临时图片', () => {
  const origin = 'https://supply.test'
  assert.equal(mediaUrl('/assets/a.webp', ''), '/assets/a.webp')
  assert.equal(mediaUrl('/media/abc', origin), origin + '/media/abc')
  assert.deepEqual(
    candidates(['/assets/a.webp', '/media/abc', '/assets/a.webp', '/assets/rack.webp', null], origin),
    [origin + '/assets/a.webp', origin + '/media/abc', origin + '/assets/rack.webp'],
  )
  for (const src of [
    'blob:x',
    'data:image/png,..',
    'https://another.test/a',
    '//another.test',
    '/media/../admin',
    '/admin/products',
  ])
    assert.equal(mediaUrl(src, origin), '')
})
