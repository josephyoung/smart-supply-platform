import type { Models } from './http'

export function amount(raw: string) {
  const text = raw.trim()
  if (!/^\d{1,16}(\.\d{1,2})?$/.test(text)) throw new Error('请输入非负金额，最多两位小数')
  const [int, dec = ''] = text.split('.')
  return int.replace(/^0+(?=\d)/, '') + '.' + dec.padEnd(2, '0')
}
export function money(value: string | null | undefined, symbol = '') {
  if (value == null) return '暂无'
  const [int, dec = ''] = value.split('.')
  return symbol + int.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + '.' + dec.padEnd(2, '0')
}
export function inventory(count: number | null, unit?: string) {
  if (count === null) return '暂无'
  if (count === 0) return '无货'
  return unit ? count + ' ' + unit : String(count)
}
export function minimum({
  global_reference_min_usd: usd,

  starting_at,
}: Pick<Models['Card'], 'global_reference_min_usd' | 'reference_count' | 'starting_at'>) {
  if (usd == null) return '暂无'
  return money(usd, '$') + (starting_at ? ' 起' : '')
}

// 接口时间戳带时区。用 UTC 字段展示东八区，不依赖小程序的 Intl 实现。
export function beijing(time?: string | null) {
  if (!time) return '暂无'
  const ms = Date.parse(time)
  if (!Number.isFinite(ms)) return '暂无'
  return new Date(ms + 8 * 3600000).toISOString().slice(0, 16).replace('T', ' ')
}
export const today = () => beijing(new Date().toISOString()).slice(0, 10)

export function priceRange(
  low: string | null | undefined,
  high: string | null | undefined,
  symbol = '',
) {
  if (low == null) return '暂无'
  const first = money(low, symbol)
  return high != null && high !== low ? first + ' – ' + money(high, symbol) : first
}

export function quoteNeedsRefresh(row: Models['Reference']) {
  return row.mode === 'auto' && (row.needs_refresh === true || row.status === 'expired')
}
export function publicationText(row: {
  publication_display?: string | null
  published_on?: string | null
  published_at?: string | null
}) {
  const text =
    row.publication_display || row.published_on || (row.published_at ? beijing(row.published_at) : '')
  if (!text) return '来源未注明发布时间'
  return row.published_at && !row.published_on ? text + '（北京时间）' : text
}

export function visibleQuote<T extends Models['Reference']>(row: T): T {
  if (
    row.mode === 'auto' &&
    row.status === 'expired' &&
    row.reference_usd == null &&
    row.reference_cny == null &&
    row.original_amount == null &&
    row.last_verified
  )
    return { ...row, ...row.last_verified }
  return row
}
export function refreshText(row: Models['Reference']) {
  switch (row.refresh_status) {
    case 'queued':
      return '刷新排队中'
    case 'running':
      return '刷新中'
    case 'missing':
      return '本次未查到新价'
    case 'failed':
      return row.original_amount != null || row.reference_usd != null
        ? '刷新失败，沿用上次报价'
        : '刷新失败'
    default:
      return ''
  }
}
export function conditions(row: Models['Reference']) {
  return [row.source_role, row.availability, row.condition, row.tax_shipping]
    .filter(Boolean)
    .join(' · ')
}
export const events = ['国内展会', '海外展会', '线上活动'] as const
export type EventType = (typeof events)[number]
export const sections = {
  intro: '企业简介',
  strengths: '企业优势',
  credentials: '荣誉资质',
  exhibitions: '参展动态',
  overview: '业务概况',
} as const
export type Section = keyof typeof sections
export type Group = Exclude<Section, 'intro' | 'overview'>
