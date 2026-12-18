import { ApiError, type Models } from '../../../shared/http'
import { money } from '../../../shared/format'

export type Preview = Models['Preview-Output']
type Values = Pick<Models['OwnerProduct'], 'owner_floor_cny' | 'domestic' | 'overseas'>
export type Line = { line: number; name: string; before: Values; after: Values }

export function applicable(batch: Preview | undefined, previewed: string, draft: string) {
  return batch?.can_apply &&
    batch.id &&
    !batch.errors.length &&
    batch.changes.length &&
    previewed === draft
    ? batch.id
    : null
}
export function needsPreview(e: ApiError) {
  return e.status === 409 || e.status === 404
}
export function quoteValue(v: Values, field: keyof Values) {
  return field === 'owner_floor_cny' ? money(v[field]) : String(v[field] ?? '暂无')
}
