import { useEffect, useRef, useState } from 'react'
import { ApiError } from '../../../shared/http'
import { Scope } from '../../../shared/resource'
import { access, consoleApi as api, type Models } from '../api'

export type Run = Models['Run']
export function canRetry(row: Run) {
  if (row.state === 'failed') return true
  if (row.state !== 'done') return false
  return (
    row.result.outcome === 'partial' ||
    ((row.kind === 'market' || row.kind === 'fx') && row.result.status === 'missing')
  )
}
export type Kind = 'fx' | 'market' | 'news'
type Tracker = { load: () => void; add: (ids: string[]) => void }
export const pending = (row: Run) => row.state === 'queued' || row.state === 'running'

export function useRuns(settled: () => void) {
  const notify = useRef(settled)
  notify.current = settled
  const tracker = useRef<Tracker>()
  const [rows, setRows] = useState<Run[]>([])
  const [error, setError] = useState<ApiError>()
  const [loading, setLoading] = useState(true)
  const [batch, setBatch] = useState<string[]>([])

  useEffect(() => {
    let scope = new Scope()
    let timer: ReturnType<typeof setTimeout>
    let running = false
    let refresh = true
    let rerun = false
    const jobs = new Map<string, Run>()
    const watch = new Set<string>()
    const queue = (now = false) => {
      if (scope.cancelled || access() !== 'ready') return
      clearTimeout(timer)
      if (running) {
        rerun = true
        return
      }
      timer = setTimeout(cycle, now ? 0 : 2500)
    }
    async function cycle() {
      const session = scope
      if (running || session.cancelled || access() !== 'ready') return
      running = true
      let changed = false
      let problem: ApiError | undefined
      try {
        if (refresh) {
          refresh = false
          for (let offset = 0; !session.cancelled; offset += 100) {
            const result = await api('get', '/admin/runs', {
              query: { offset, limit: 100 },
              scope: session,
            })
            if (session.cancelled) return
            for (const row of result.items) {
              if (pending(row)) watch.add(row.id)
              else {
                watch.delete(row.id)
                if (!row.preview && jobs.has(row.id) && jobs.get(row.id)?.state !== row.state)
                  changed = true
              }
              jobs.set(row.id, row)
            }
            if (result.items.length < 100) break
          }
          setRows([...jobs.values()])
        }
        const todo = [...watch]
        let cursor = 0
        async function read() {
          while (cursor < todo.length && !session.cancelled && access() === 'ready') {
            const id = todo[cursor++]
            try {
              const row = await api('get', '/admin/runs/{ident}', {
                params: { ident: id },
                scope: session,
              })
              if (session.cancelled) return
              jobs.set(row.id, row)
              if (!pending(row)) {
                watch.delete(id)
                if (!row.preview) changed = true
              }
            } catch (e) {
              if (e instanceof ApiError && e.status === 404) {
                watch.delete(id)
                jobs.delete(id)
              }
              problem = e instanceof ApiError ? e : new ApiError(0)
            }
          }
        }
        await Promise.all(Array.from({ length: Math.min(todo.length, 4) }, read))
      } catch (e) {
        problem = e instanceof ApiError ? e : new ApiError(0)
      } finally {
        running = false
        if (!session.cancelled) {
          if (!refresh) setLoading(false)
          setRows([...jobs.values()].sort((a, b) => Date.parse(b.created) - Date.parse(a.created)))
          setError(problem)
          if (changed) notify.current()
        }
        if (rerun || watch.size) {
          queue(rerun)
          rerun = false
        }
      }
    }
    const load = () => {
      refresh = true
      queue(true)
    }
    tracker.current = {
      load,
      add(ids) {
        ids.forEach((id) => watch.add(id))
        queue(true)
      },
    }
    const visibility = () => {
      if (document.visibilityState === 'hidden') {
        clearTimeout(timer)
        scope.cancel()
      } else {
        if (scope.cancelled) scope = new Scope()
        load()
      }
    }
    visibility()
    window.addEventListener('supply-resume', load)
    document.addEventListener('visibilitychange', visibility)
    return () => {
      tracker.current = undefined
      scope.cancel()
      clearTimeout(timer)
      window.removeEventListener('supply-resume', load)
      document.removeEventListener('visibilitychange', visibility)
    }
  }, [])
  const track = ({ job_ids }: Models['Submitted']) => {
    setBatch(job_ids)
    tracker.current?.add(job_ids)
  }
  const retry = async (row: Run) => {
    if (!canRetry(row)) throw new ApiError(409, 'failed_run_required')
    track(await api('post', '/admin/runs/{ident}/retry', { params: { ident: row.id } }))
  }
  const reload = () => {
    setLoading(true)
    tracker.current?.load()
  }
  return { rows, error, loading, batch, track, retry, reload, dismiss: () => setBatch([]) }
}
export type Runs = ReturnType<typeof useRuns>
