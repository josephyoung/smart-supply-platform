import { consoleApi as api, type Models } from '../api'
import type { Kind } from './useRuns'
export const kinds = { fx: '汇率', market: '全球参考价', news: '资讯' }
export const warning =
  '调整区域或来源会取消相关未结束任务并重置到期时间，已启用目标可能在下一轮扫描执行。'
export type Plan = { id: string; name: string } & (
  | { kind: 'fx'; data: Models['FXSchedule'] }
  | { kind: 'market'; data: Models['Rule-Output'] }
  | { kind: 'news'; data: Models['Source-Output'] }
)
export const keyOf = (p: Plan) => p.kind + ':' + p.id
export const available = (p: Plan) =>
  p.kind === 'fx' || (p.data.enabled && (p.kind !== 'market' || p.data.configured))
export function frequency(p: Plan) {
  if (p.kind === 'fx') return '每天 ' + p.data.at_local.slice(0, 5)
  const m = p.data.interval_minutes
  return '每 ' + (m % 60 ? m + ' 分钟' : m / 60 + ' 小时')
}
export function scopeText(p: Plan) {
  if (p.kind === 'market') return '全部启用型号'
  if (p.kind === 'fx') return '当日 USD/CNY'
  return (p.data.kind === 'page' ? '网页' : p.data.kind === 'rss' ? 'RSS' : '搜索') + '来源'
}
export type Timing = Partial<
  Pick<Models['FXSchedule'], 'at_local' | 'max_retries' | 'retry_minutes'>
> & { interval_minutes?: number }
export function savePlan(
  p: Plan,
  change: Timing | { enabled: boolean },
  expected_version = p.data.version,
) {
  if (p.kind === 'fx') {
    const patch: Models['EditSchedule'] = { expected_version }
    if ('enabled' in change) patch.enabled = change.enabled
    else {
      if (change.at_local !== p.data.at_local.slice(0, 5)) patch.at_local = change.at_local
      if (change.retry_minutes !== p.data.retry_minutes) patch.retry_minutes = change.retry_minutes
      if (change.max_retries !== p.data.max_retries) patch.max_retries = change.max_retries
      if (Object.values(patch).filter((v) => v !== undefined).length === 1)
        throw new Error('尚未修改计划')
    }
    return api('patch', '/admin/fx-schedule', { body: patch })
  }
  if (
    !('enabled' in change) &&
    (!change.interval_minutes || change.interval_minutes === p.data.interval_minutes)
  )
    throw new Error('尚未修改计划')
  const body = {
    expected_version,
    ...('enabled' in change
      ? { enabled: change.enabled }
      : { interval_minutes: change.interval_minutes }),
  }
  return p.kind === 'market'
    ? api('patch', '/admin/market-rules', { body: { changes: { [p.id]: body } } })
    : api('patch', '/admin/news-sources/{ident}', { params: { ident: p.id }, body })
}
export function matchPlan(plans: Plan[], kind: string, id: string) {
  return plans.find((p) => p.kind === kind && (kind === 'fx' || p.id === id))
}
export type Filter = Kind | 'all'
export function requestScope(
  kind: Kind,
  choices: Plan[],
  models: { sku: string }[],
  target?: string,
  sku?: string,
) {
  if (kind === 'fx') return { count: 1 }
  const eligible = choices.filter((p) => p.kind === kind && available(p))
  const n = target === '*' ? eligible.length : eligible.filter((p) => p.id === target).length
  const m =
    kind === 'news' ? 1 : sku === '*' ? models.length : models.filter((p) => p.sku === sku).length
  if (!n || !m || !target || (kind === 'market' && !sku)) return
  return {
    count: n * m,
    region: kind === 'market' && target !== '*' ? target : undefined,
    sku: kind === 'market' && sku !== '*' ? sku : undefined,
    source_id: kind === 'news' && target !== '*' ? target : undefined,
  }
}
