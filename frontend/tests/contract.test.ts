import './dom'
import assert from 'node:assert/strict'
import test, { mock } from 'node:test'
import { consoleApi, access, resumeAccess } from '../admin/src/api'
import { ApiError, readResponse, urlFor } from '../shared/http'

test('按路径分段编码，过滤空选项，保留零值和显式下架筛选', () => {
  assert.equal(
    urlFor(
      '/admin/news/{ident}',
      { ident: 'a/b' },
      { q: '算力 100+', offset: 0, visible: false, category_id: undefined },
    ),
    '/admin/news/a%2Fb?q=%E7%AE%97%E5%8A%9B+100%2B&offset=0&visible=false',
  )
  assert.throws(() => urlFor('/v1/products/{sku}', {}))
})

test('网关失效、字段错误和非 JSON 响应均不泄露原始响应', () => {
  assert.throws(
    () => readResponse(401, { detail: 'admin_required' }),
    (e: ApiError) => e.status === 401 && e.code === 'admin_required',
  )
  assert.throws(
    () => readResponse(422, { detail: [{ loc: ['body', 'rate'], input: 'secret' }] }),
    (e: ApiError) => e.fields.join() === 'rate' && !e.message.includes('secret'),
  )
  assert.throws(
    () => readResponse(200, '<html>login</html>'),
    (e: ApiError) => e.code === 'invalid_response',
  )
  assert.deepEqual(readResponse(200, []), [])
})

test('401 后禁止继续发管理请求，503 暂停写入，主动检查恢复后再放行', async () => {
  const sent: RequestInit[] = []
  let status = 401
  const fetcher = mock.method(globalThis, 'fetch', async (_url: string, init: RequestInit) => {
    sent.push(init)
    return Response.json(status === 200 ? { status: 'ready' } : { detail: 'admin_required' }, {
      status,
    })
  })
  try {
    await assert.rejects(consoleApi('get', '/admin/products', {}))
    assert.equal(access(), 'expired')
    await assert.rejects(consoleApi('get', '/admin/products', {}))
    assert.equal(sent.length, 1)
    status = 503
    await assert.rejects(resumeAccess())
    assert.equal(access(), 'expired')
    await assert.rejects(consoleApi('get', '/admin/products', {}))
    assert.equal(sent.length, 2)
    status = 200
    await resumeAccess()
    status = 503
    await assert.rejects(consoleApi('get', '/admin/products', {}))
    assert.equal(access(), 'unavailable')
    const count = sent.length
    await assert.rejects(
      consoleApi('delete', '/admin/media/{ident}', {
        params: { ident: 'id' },
        body: { section: 'intro', markdown: '草稿' },
      }),
    )
    assert.equal(sent.length, count)
    status = 200
    await resumeAccess()
    assert.equal(access(), 'ready')
    await consoleApi('delete', '/admin/media/{ident}', {
      params: { ident: 'id' },
      body: { section: 'intro', markdown: '草稿' },
    })
    const last = sent.at(-1)!
    assert.equal(JSON.parse(String(last.body)).markdown, '草稿')
    assert.equal(new Headers(last.headers).has('Authorization'), false)
    assert.equal(new Headers(last.headers).get('X-Requested-With'), 'SupplyConsole')
  } finally {
    fetcher.mock.restore()
  }
})
