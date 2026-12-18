import { useCallback, useEffect, useRef } from 'react'
import { useResource, type Scope } from '../../shared/resource'

type Page = { items: unknown[]; total: number }
export function usePaged<T extends Page>(
  key: string,
  fetchPage: (offset: number, limit: number, scope: Scope) => Promise<T>,
  size = 18,
  delay = 0,
) {
  const cache = useRef<{ key: string; data?: T; append: boolean }>({ key, append: false })
  useEffect(() => {
    cache.current = { key, append: false }
  }, [key])
  const request = useResource(
    key,
    async (scope) => {
      const prev = cache.current.key === key ? cache.current.data : undefined
      const append = prev && cache.current.append
      const items = append ? prev.items.slice() : []
      const target = append ? items.length + size : Math.max(size, prev?.items.length ?? 0)
      let page: T
      do {
        const limit = Math.min(200, target - items.length)
        page = await fetchPage(items.length, limit, scope)
        items.push(...page.items)
        if (scope.cancelled || page.items.length < limit || items.length >= page.total) break
      } while (items.length < target)
      const data = { ...page, items } as T
      if (!scope.cancelled) cache.current = { key, data, append: false }
      return data
    },
    delay,
  )
  const { data, loading } = request
  const hasMore = !!data && data.items.length < data.total
  const refresh = request.reload
  const reload = useCallback(() => {
    cache.current.append = false
    refresh()
  }, [refresh])
  const more = () => {
    if (loading || !hasMore || cache.current.append) return
    cache.current.append = true
    refresh()
  }
  return { ...request, hasMore, more, reload }
}
