import type { Query } from '../../shared/http'

type MarketQuery = Query<'/v1/products'>
export type Filters = { q: string; series: string } & Required<Pick<MarketQuery, 'stock' | 'order'>>
export const stockAndOrder = { stock: 'all', order: 'default' } as const
export const defaults: Filters = { q: '', series: '', ...stockAndOrder }
export const stockNames = {
  all: '不限',
  any: '仅看有货',
  domestic: '国内仓有货',
  overseas: '海外仓有货',
}
export const orderNames = { default: '默认排序', asc: '价格从低到高', desc: '价格从高到低' }
export function filters(
  current: Filters,
  action: { remove: keyof Filters } | { patch: Partial<Filters> } | { clear: true },
): Filters {
  if ('clear' in action) return defaults
  if ('remove' in action) return { ...current, [action.remove]: defaults[action.remove] }
  return { ...current, ...action.patch }
}
