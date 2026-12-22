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
  reference_count: count,
  starting_at,
}: Pick<Models['Card'], 'global_reference_min_usd' | 'reference_count' | 'starting_at'>) {
  if (count === 0 || usd == null) return '暂无'
  return money(usd, '$') + (count > 1 && starting_at ? ' 起' : '')
}

// 接口时间戳带时区。用 UTC 字段展示东八区，不依赖小程序的 Intl 实现。
export function beijing(time?: string | null) {
  if (!time) return '暂无'
  const ms = Date.parse(time)
  if (!Number.isFinite(ms)) return '暂无'
  return new Date(ms + 8 * 3600000).toISOString().slice(0, 16).replace('T', ' ')
}
export const today = () => beijing(new Date().toISOString()).slice(0, 10)

export const regions = {
  CN_MAINLAND: '中国大陆',
  NORTH_AMERICA: '北美',
  EUROPE: '欧洲',
  APAC_EX_CN: '亚太（不含中国大陆）',
} as const
export type Region = keyof typeof regions
export const regionCodes = Object.keys(regions) as Region[]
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
