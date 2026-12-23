import assert from 'node:assert/strict'
import test from 'node:test'
import { referenceChanges, ruleChanges, readDirectory } from '../admin/src/rates/pricing'

test('四区只写改动，冲突重读后未改行不被覆盖，清空和恢复自动不附价格', () => {
  const original = [
    { region: 'CN_MAINLAND', mode: 'auto', reference_usd: '100.00', version: 1 },
    { region: 'NORTH_AMERICA', mode: 'manual', reference_usd: '100.00', version: 3 },
    { region: 'EUROPE', mode: 'clear', reference_usd: null, version: 2 },
    { region: 'APAC_EX_CN', mode: 'auto', reference_usd: null, version: 0 },
  ] as const
  const latest = original.map((row) => ({ ...row, version: row.version + 1 }))
  latest[3] = { ...latest[3], version: 5 }
  assert.deepEqual(
    referenceChanges(original, latest, {
      CN_MAINLAND: { mode: 'manual', value: '100' },
      NORTH_AMERICA: { mode: 'clear', value: '100.00' },
      EUROPE: { mode: 'auto' },
      APAC_EX_CN: { mode: 'auto' },
    }),
    {
      CN_MAINLAND: { mode: 'manual', expected_version: 2, value: '100.00' },
      NORTH_AMERICA: { mode: 'clear', expected_version: 4 },
      EUROPE: { mode: 'auto', expected_version: 3 },
    },
  )
  const row = {
    region: 'EUROPE',
    instruction: '公开报价',
    enabled: true,
    interval_minutes: 360,
    valid_hours: 48,
    version: 12,
  }
  assert.deepEqual(
    ruleChanges([row], [{ ...row, version: 13 }], { EUROPE: { ...row, valid_hours: 12 } }),
    { EUROPE: { expected_version: 13, valid_hours: 12 } },
  )
})

test('参考价型号完整翻页，按系列分组，只包含启用项', async () => {
  const items = Array.from({ length: 201 }, (_, i) => ({
    name: '型号' + i,
    sku: String(i),
    series: i % 2 ? 'B' : 'A',
    active: i !== 7,
  }))
  const directory = await readDirectory(async (offset, limit) => ({
    items: items.slice(offset, offset + limit),
    day: '2026-12-17',
    total: items.length,
  }))
  assert.equal(directory.items.length, 200)
  assert.equal(directory.groups[0].options.at(-1)?.value, '200')
  assert.equal(
    directory.groups[1].options.some((row) => row.value === '7'),
    false,
  )
})

test('按动态区域 ID 处理重排后的版本及名称、排序差量', () => {
  const row = {
    region: 'TEST5',
    label: '第五区',
    sort: 2,
    version: 8,
    enabled: true,
    instruction: '公开报价',
    interval_minutes: 10,
    valid_hours: 1,
  }
  const draft = { ...row, enabled: false, interval_minutes: 90 }
  assert.deepEqual(ruleChanges([row], [row], { TEST5: draft }), {})
  assert.deepEqual(
    ruleChanges(
      [row],
      [
        { ...row, region: 'other' },
        { ...row, version: 9 },
      ],
      { TEST5: { ...row, sort: 0, label: ' 新市场 ' } },
    ),
    { TEST5: { expected_version: 9, sort: 0, label: '新市场' } },
  )
})
