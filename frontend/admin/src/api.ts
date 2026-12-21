import { apiPrefix } from './paths'
import { ApiError, readResponse, requireReady, urlFor } from '../../shared/http'
import type { Models, Operation, Output, ParametersFor, Path, RequestBody } from '../../shared/http'
import type { Scope } from '../../shared/resource'

export type { Models }
type Method = 'get' | 'post' | 'put' | 'patch' | 'delete'
type AdminPath<M extends Method> = {
  [P in Extract<Path, `/admin/${string}`>]: Operation<P, M> extends never ? never : P
}[Extract<Path, `/admin/${string}`>]
type Options<T> = ParametersFor<T> & RequestBody<T> & { scope?: Scope }

type Access = 'ready' | 'expired' | 'unavailable'
let state: Access = 'ready'
const observers = new Set<() => void>()
export const access = () => state
export function listen(fn: () => void) {
  observers.add(fn)
  return () => {
    observers.delete(fn)
  }
}
function setAccess(next: Access) {
  state = next
  for (const fn of observers) fn()
}

async function request<T>(method: Method, url: string, body?: unknown, scope?: Scope): Promise<T> {
  const controller = new AbortController()
  const unbind = scope?.onCancel(() => controller.abort())
  const timeout = setTimeout(() => controller.abort(), body instanceof FormData ? 90000 : 30000)
  try {
    const headers = new Headers({ 'X-Requested-With': 'SupplyConsole', Accept: 'application/json' })
    const json = body !== undefined && !(body instanceof FormData)
    if (json) headers.set('Content-Type', 'application/json')
    const res = await fetch(apiPrefix + url, {
      method: method.toUpperCase(),
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'manual',
      headers,
      signal: controller.signal,
      body: json ? JSON.stringify(body) : (body as FormData | undefined),
    })
    if (res.type === 'opaqueredirect' || res.status === 401) {
      setAccess('expired')
      throw new ApiError(401, 'admin_required')
    }
    if (res.status === 503 && state !== 'expired') setAccess('unavailable')
    return readResponse<T>(res.status, await res.json().catch(() => null))
  } catch (e) {
    throw e instanceof ApiError ? e : new ApiError(0)
  } finally {
    unbind?.()
    clearTimeout(timeout)
  }
}

// 只有用户主动恢复后才重新开放请求。恢复时先检查服务，再校验管理会话。
export async function resumeAccess() {
  requireReady(await request<Record<string, string>>('get', '/health/ready'))
  await request('get', '/admin/products?limit=1')
  setAccess('ready')
  window.dispatchEvent(new Event('supply-resume'))
}
export async function checkHealth() {
  return requireReady(await request<Record<string, string>>('get', '/health/ready'))
}
export const checkProcess = () => request<Record<string, string>>('get', '/health/live')

export async function consoleApi<M extends Method, P extends AdminPath<M>>(
  method: M,
  path: P,
  options: Options<Operation<P, M>>,
): Promise<Output<Operation<P, M>>> {
  if (state === 'expired') throw new ApiError(401, 'admin_required')
  if (state === 'unavailable' && method !== 'get') throw new ApiError(503)
  return request(method, urlFor(path, options.params, options.query), options.body, options.scope)
}

export function upload(path: '/admin/media', file: File): Promise<Models['Media']>
export function upload(path: '/admin/markdown/import', file: File): Promise<Models['Imported']>
export function upload(path: '/admin/quote-imports/file', file: File): Promise<Models['Preview-Output']>
export function upload(
  path: '/admin/media' | '/admin/markdown/import' | '/admin/quote-imports/file',
  file: File,
) {
  const body = new FormData()
  body.append('file', file)
  return consoleApi('post', path, { body })
}
