import type { Models } from '../../../shared/http'
import { amount } from '../../../shared/format'

type Entry = Partial<Pick<Models['OwnerProduct'], 'model_revision'>> &
  Pick<Models['OwnerProduct'], 'sku' | 'name' | 'series' | 'active'>
type Batch = { day: string; items: Entry[]; total: number }

export async function readDirectory(read: (offset: number, limit: number) => Promise<Batch>) {
  const items: Entry[] = []
  let offset = 0
  let day: string
  while (true) {
    const page = await read(offset, 200)
    day = page.day
    items.push(...page.items.filter((row) => row.active))
    offset += page.items.length
    if (!page.items.length || offset >= page.total) break
  }
  const groups = new Map<string, { label: string; value: string }[]>()
  for (const { sku, name, series } of items) {
    const options = groups.get(series) ?? []
    options.push({ label: name, value: sku })
    groups.set(series, options)
  }
  return { items, day, groups: Array.from(groups, ([label, options]) => ({ label, options })) }
}

export type OwnerReference = Models['OwnerReference']
export type Rule = Models['Rule-Output']
type RefBase = Pick<OwnerReference, 'region' | 'version' | 'mode' | 'reference_usd'>
export type PriceDraft = Record<string, { mode: OwnerReference['mode']; value?: string | null }>
export type RuleFields = Partial<Pick<Rule, 'label' | 'sort'>> &
  Pick<Rule, 'enabled' | 'instruction' | 'interval_minutes' | 'valid_hours'>
export type RuleDraft = Record<string, RuleFields>

// 比较始终针对打开时的原值。409 重读只提供新的并发版本，不把别人改过的行当作本地改动。
function version(latest: readonly { region: string; version: number }[], region: string) {
  const item = latest.find((v) => v.region === region)
  if (!item) throw new Error('区域已变更，请重新打开')
  return item.version
}
export function referenceChanges(
  original: readonly RefBase[],
  latest: readonly RefBase[],
  draft: PriceDraft,
) {
  const changes: Models['Changes']['changes'] = {}
  for (const row of original) {
    const value = draft[row.region]
    if (!value) continue
    const mode = value.mode
    const usd = mode === 'manual' ? amount(value.value ?? '') : undefined
    if (mode === row.mode && (mode !== 'manual' || usd === row.reference_usd)) continue
    changes[row.region] = {
      expected_version: version(latest, row.region),
      mode,
      ...(usd ? { value: usd } : {}),
    }
  }
  return changes
}

type RuleBase = RuleFields & Pick<Rule, 'region' | 'version'>
export function ruleChanges(original: RuleBase[], latest: RuleBase[], draft: RuleDraft) {
  const changes: Models['Rules']['changes'] = {}
  for (const row of original) {
    const value = draft[row.region]
    if (!value) continue
    const patch: Models['Rule-Input'] = { expected_version: version(latest, row.region) }
    if (value.label != null && value.label.trim() !== row.label) patch.label = value.label.trim()
    if (value.sort != null && value.sort !== row.sort) patch.sort = value.sort
    if (row.enabled !== value.enabled) patch.enabled = value.enabled
    if (row.instruction !== value.instruction.trim()) patch.instruction = value.instruction.trim()
    if (row.interval_minutes !== value.interval_minutes) patch.interval_minutes = value.interval_minutes
    if (row.valid_hours !== value.valid_hours) patch.valid_hours = value.valid_hours
    if (Object.keys(patch).length > 1) changes[row.region] = patch
  }
  return changes
}

export const modeText = { auto: '自动', manual: '人工锁定', clear: '持续清空' }
export const statusText: Record<OwnerReference['status'], string> = {
  unconfigured: '未配置或停用',
  awaiting_collection: '待采集',
  queued: '排队中',
  running: '采集中',
  fresh: '自动价有效',
  manual: '人工锁定',
  cleared: '持续清空',
  missing: '无可信报价',
  expired: '已过期',
  failed: '采集失败',
}
