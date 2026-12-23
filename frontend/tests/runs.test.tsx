import './dom'
import { act, renderHook, waitFor } from '@testing-library/react'
import { test, mock } from 'node:test'
import assert from 'node:assert/strict'
import { useRuns } from '../admin/src/tasks/useRuns'

test('离页停止，列表恢复任务，跟踪一批的全部 ID，部分失败可重试且预览不发布', async () => {
  let active = 0,
    peak = 0,
    refreshes = 0
  const polled: string[] = []
  const row = (id: string, state = 'queued') => ({
    id,
    kind: 'news',
    state,
    preview: id === 'preview',
    result: { added: 1 },
  })
  const fetcher = mock.method(globalThis, 'fetch', async (url: string) => {
    if (url.startsWith('/admin/runs?'))
      return Response.json({ items: [row('old'), { ...row('price'), kind: 'market' }] })
    if (url.endsWith('/retry'))
      return Response.json({ job_id: 'new', job_ids: ['new'] }, { status: 202 })
    const id = url.split('/').at(-1)!
    polled.push(id)
    peak = Math.max(++active, peak)
    await new Promise((resolve) => setTimeout(resolve, 15))
    active--
    return Response.json(row(id, id === 'fail' ? 'failed' : id === 'cancel' ? 'cancelled' : 'done'))
  })
  const tracker = renderHook(() =>
    useRuns('news', () => {
      refreshes++
    }),
  )
  try {
    await waitFor(() =>
      assert.equal(tracker.result.current.rows.find((r) => r.id === 'old')?.state, 'done'),
    )
    act(() => tracker.result.current.reload())
    assert.equal(tracker.result.current.loading, true)
    await waitFor(() => assert.equal(tracker.result.current.loading, false))
    const afterResume = refreshes
    act(() => tracker.result.current.track({ job_id: 'preview', job_ids: ['preview'] }))
    await waitFor(() =>
      assert.equal(tracker.result.current.rows.find((r) => r.id === 'preview')?.state, 'done'),
    )
    assert.equal(refreshes, afterResume)
    act(() =>
      tracker.result.current.track({ job_id: 'ok', job_ids: ['ok', 'fail', 'cancel', '3', '4', '5'] }),
    )
    await waitFor(() => assert.equal(tracker.result.current.rows.length, 8))
    assert.equal(peak <= 4, true)
    assert.equal(polled.includes('price'), false)
    assert.ok(refreshes > afterResume)
    const failed = tracker.result.current.rows.find((r) => r.state === 'failed')!
    await act(async () => tracker.result.current.retry(failed))
    await waitFor(() => assert.ok(tracker.result.current.rows.some((r) => r.id === 'new')))
    await assert.rejects(
      tracker.result.current.retry(tracker.result.current.rows.find((r) => r.state === 'cancelled')!),
    )
    tracker.unmount()
  } finally {
    fetcher.mock.restore()
  }
})

import { canRetry, type Run } from '../admin/src/tasks/useRuns'
test('仅失败、部分完成或查价与汇率无结果可重试', () => {
  for (const kind of ['market', 'fx', 'news']) {
    const check = (state: string, result: object = {}) => canRetry({ kind, state, result } as Run)
    assert.ok(check('failed'))
    assert.ok(check('done', { outcome: 'partial' }))
    assert.equal(check('done', { status: 'missing' }), kind !== 'news')
    for (const state of ['queued', 'running', 'cancelled'])
      assert.equal(check(state, { outcome: 'partial' }), false)
    assert.equal(check('done', { status: 'quoted' }), false)
  }
})
