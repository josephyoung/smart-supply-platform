import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError } from './http'

// 微信的 RequestTask 与浏览器 fetch 取消方式不同，失效的响应在这里统一丢弃。
export class Scope {
  private handlers = new Set<() => void>()
  cancelled = false

  onCancel(handler: () => void) {
    if (this.cancelled) handler()
    else this.handlers.add(handler)
    return () => {
      this.handlers.delete(handler)
    }
  }
  cancel() {
    this.cancelled = true
    for (const handler of this.handlers) handler()
    this.handlers.clear()
  }
}

export type Resource<T> = {
  data?: T
  loading: boolean
  error?: ApiError
  reload: () => void
}

export function useResource<T>(
  key: string | null,
  load: (scope: Scope) => Promise<T>,
  delay = 0,
): Resource<T> {
  const [rev, setRev] = useState(0)
  const [state, set] = useState<{ key: string | null; data?: T; loading: boolean; error?: ApiError }>({
    key: null,
    loading: false,
  })
  const reload = useCallback(() => setRev((value) => value + 1), [])
  const read = useRef(load)
  read.current = load
  useEffect(() => {
    if (key == null) {
      set((prev) => (prev.key === null ? prev : { key: null, loading: false }))
      return
    }
    const scope = new Scope()
    set((prev) => ({ key, loading: true, data: prev.key === key ? prev.data : undefined }))
    const run = async () => {
      try {
        const data = await read.current(scope)
        if (!scope.cancelled) set({ key, data, loading: false })
      } catch (e) {
        if (!scope.cancelled)
          set((prev) => ({
            key,
            loading: false,
            data: e instanceof ApiError && e.status === 404 ? undefined : prev.data,
            error: e instanceof ApiError ? e : new ApiError(0),
          }))
      }
    }
    const timer = setTimeout(run, delay)
    return () => {
      clearTimeout(timer)
      scope.cancel()
    }
  }, [key, rev, delay])
  return state.key === key ? { ...state, reload } : { loading: key != null, reload }
}
