import { priceRange } from '../../../shared/format'
import { pending, type Run } from './useRuns'
const stateText: Record<string, string> = {
  queued: '排队中',
  running: '执行中',
  done: '已完成',
  failed: '失败',
  cancelled: '已取消',
}
const reasons: Record<string, string> = {
  incomplete_scan: '仍有来源未扫描完成',
  review_incomplete: '报价复核未完成',
  token_budget_reached: '已达到模型预算',
  budget_reached: '已达到本批预算',
  outside_collection_window: '超出采集时间范围',
  invalid_article_fields: '部分资讯字段无效',
  no_price: '未取得可用报价',
  agent_timeout: '采集超时',
  rate_limited: '上游限流',
  missing_model_configuration: '缺少模型配置',
  configuration_changed: '配置已变更，请按新配置提交',
  install_pi_runtime: '需安装 Pi 运行时',
}
export function reason(value: unknown) {
  const code = typeof value === 'string' ? value : ''
  return Object.hasOwn(reasons, code) ? reasons[code] : '未能完成，请核对配置及采集服务'
}

export function resultText(row: Run) {
  if (pending(row))
    return Date.now() - Date.parse(row.created) > 180000 ? '等待较久，请稍后刷新执行记录。' : '等待结果'
  const { result: r } = row
  if (row.state === 'cancelled') return '请按最新配置重新提交'
  if (row.state !== 'done') return reason(r.reason)
  const partial =
    r.outcome === 'partial' && (r.reason || r.continuation_stopped)
      ? reason(r.reason || r.continuation_stopped) + ' · '
      : ''
  if (row.kind === 'market') {
    const q = r.quote
    if (
      r.status === 'quoted' &&
      q &&
      typeof q === 'object' &&
      'amount' in q &&
      'currency' in q &&
      typeof q.amount === 'string'
    )
      return (
        partial +
        String(q.currency) +
        ' ' +
        priceRange(
          q.amount,
          'amount_max' in q && typeof q.amount_max === 'string' ? q.amount_max : null,
        )
      )
    return partial + (r.status === 'review_pending' ? '复核未完成' : '本次未找到新价')
  }
  if (row.kind === 'fx') {
    const crosses = Array.isArray(r.applied_crosses) ? r.applied_crosses.join('、') : ''
    if (r.status === 'missing') return partial + '本次未查到汇率'
    const state =
      r.applied === 'updated'
        ? '已更新'
        : r.applied === 'unchanged'
          ? '汇率未变'
          : r.applied === 'manual_preserved'
            ? '保留人工汇率'
            : ''
    return (
      partial +
      [
        r.cross_currency ? '交叉汇率 ' + r.cross_currency : r.rate,
        r.source_day,
        state,
        crosses && '已采用 ' + crosses,
      ]
        .filter(Boolean)
        .join(' · ')
    )
  }
  if (row.preview) return partial + `候选 ${Array.isArray(r.items) ? r.items.length : 0} 条`

  const counts = [Number(r.added) > 0 ? '新增 ' + r.added + ' 条' : '无新增']
  if (r.omitted_count) counts.push('遗漏 ' + r.omitted_count + ' 条')
  if (r.duplicates) counts.push('重复 ' + r.duplicates + ' 条')
  if (r.excluded_count) counts.push('排除 ' + r.excluded_count + ' 条')
  return partial + counts.join('，')
}
export function status(row: Run) {
  if (row.state === 'done') {
    if (row.result.outcome === 'partial') return '部分完成'
    if (row.result.status === 'review_pending') return '待复核'
    if (row.result.status === 'missing') return row.kind === 'fx' ? '未取得汇率' : '未找到新价'
  }
  return stateText[row.state] ?? row.state
}
