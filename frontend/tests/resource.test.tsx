import './dom'
import { usePaged } from '../customer/src/paging'
import { act, renderHook, waitFor } from '@testing-library/react'
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { useResource } from '../shared/resource'

test('搜索或预览变更取消旧请求，即使旧请求后完成也保留新结果', async () => {
  const responses = new Map<string, (value: string) => void>()
  let cancelled = ''
  const hook = renderHook(
    (key: string) =>
      useResource(
        key,
        (scope) =>
          new Promise<string>((resolve) => {
            responses.set(key, resolve)
            scope.onCancel(() => {
              cancelled = key
            })
          }),
      ),
    { initialProps: '旧稿' },
  )
  await waitFor(() => assert.ok(responses.has('旧稿')))
  hook.rerender('新稿')
  await waitFor(() => assert.ok(responses.has('新稿')))
  assert.equal(cancelled, '旧稿')
  await act(async () => responses.get('新稿')!('预览二'))
  await act(async () => responses.get('旧稿')!('预览一'))
  assert.equal(hook.result.current.data, '预览二')
  hook.unmount()
})

test('未完成的新筛选被取消后回到旧条件，也只读取首批', async () => {
  const hook = renderHook(
    (key: string) =>
      usePaged(
        key,
        async (offset, limit) => ({
          items: Array.from({ length: limit }, (_, i) => key + (offset + i)),
          total: 8,
        }),
        2,
        30,
      ),
    { initialProps: 'A' },
  )
  await waitFor(() => assert.equal(hook.result.current.data?.items.length, 2))
  act(() => hook.result.current.more())
  await waitFor(() => assert.equal(hook.result.current.data?.items.length, 4))
  hook.rerender('B')
  hook.rerender('A')
  await waitFor(() => assert.deepEqual(hook.result.current.data?.items, ['A0', 'A1']))
  hook.unmount()
})
test('收起单区报价或清空预览后，相同条件再次启用时不会闪回旧内容', async () => {
  let value = 0
  const hook = renderHook((key: string | null) => useResource(key, async () => ++value, 30), {
    initialProps: 'A' as string | null,
  })
  await waitFor(() => assert.equal(hook.result.current.data, 1))
  hook.rerender(null)
  hook.rerender('A')
  assert.equal(hook.result.current.data, undefined)
  await waitFor(() => assert.equal(hook.result.current.data, 2))
  hook.unmount()
})

test('追加下一页不会重复，换条件回到首批，详情返回可复查已读范围', async () => {
  let fetchSize = 5
  const hook = renderHook(
    (key: string) =>
      usePaged(
        key,
        async (offset, limit) => ({
          items: Array.from(
            { length: Math.min(limit, fetchSize - offset) },
            (_, i) => key + (offset + i),
          ),
          total: fetchSize,
        }),
        2,
      ),
    { initialProps: 'H' },
  )
  await waitFor(() => assert.deepEqual(hook.result.current.data?.items, ['H0', 'H1']))
  await act(async () => {
    hook.result.current.more()
    hook.result.current.more()
  })
  await waitFor(() => assert.deepEqual(hook.result.current.data?.items, ['H0', 'H1', 'H2', 'H3']))
  fetchSize = 3
  act(() => hook.result.current.reload())
  await waitFor(() => assert.deepEqual(hook.result.current.data?.items, ['H0', 'H1', 'H2']))
  assert.equal(hook.result.current.hasMore, false)
  hook.rerender('A')
  await waitFor(() => assert.deepEqual(hook.result.current.data?.items, ['A0', 'A1']))
  hook.unmount()
})
