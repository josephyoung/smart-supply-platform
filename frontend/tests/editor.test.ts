import { test } from 'node:test'
import assert from 'node:assert/strict'
import { insertMedia, mergeTags } from '../admin/src/editor/text'

test('光标插图只替换选区，保留前后文字及插入后的光标', () => {
  const result = insertMedia('📦一段文稿', { start: 3, end: 4 }, '![仓库](/media/id)')
  assert.equal(result.markdown, '📦一![仓库](/media/id)文稿')
  assert.equal(result.markdown.slice(result.cursor), '文稿')
  assert.equal(insertMedia('原文', null, '图').markdown, '原文图')
})
test('合并尚未确认的标签，支持中英文分隔符、去重和全部移除', () => {
  assert.deepEqual(mergeTags(['H100', '政策'], '＃h100，算力、 #GPU\n 政策,新产品'), [
    'H100',
    '政策',
    '算力',
    'GPU',
    '新产品',
  ])
  assert.deepEqual(mergeTags([], ''), [])
})
