import type { components, paths } from './schema'

export type Models = components['schemas']
export type Path = keyof paths
export type Operation<P extends Path, M extends keyof paths[P]> = NonNullable<paths[P][M]>
export type Output<T> = T extends { responses: infer Responses }
  ? Responses[keyof Responses & (200 | 201 | 202)] extends {
      content: { 'application/json': infer Data }
    }
    ? Data
    : never
  : never
export type Query<P extends Path> =
  Operation<P, 'get'> extends { parameters: { query?: infer Q } } ? Q : never
export type RouteValues = Record<string, string | number>
export type QueryValues = Record<string, string | number | boolean | undefined | null>

// 小程序不要求运行环境提供 URLSearchParams。与表单查询串一致，空格编码为 +。
function encode(s: string) {
  return encodeURIComponent(s)
    .replace(/%20/g, '+')
    .replace(/[!'()~]/g, (c) => '%' + c.charCodeAt(0).toString(16).toUpperCase())
}

export function urlFor(path: string, params: RouteValues = {}, query: QueryValues = {}) {
  const url = path.replace(/\{(\w+)\}/g, (_, key: string) => {
    const value = params[key]
    if (value == null || value === '' || value === '.' || value === '..')
      throw new Error('缺少有效的路径参数')
    return encodeURIComponent(String(value))
  })
  const search = Object.entries(query)
    .filter(([, v]) => v != null)
    .map(([k, v]) => encode(k) + '=' + encode(String(v)))
    .join('&')
  return search ? url + '?' + search : url
}

export class ApiError extends Error {
  readonly code: string
  readonly fields: string[]
  readonly info: Record<string, unknown>

  constructor(
    readonly status: number,
    detail?: unknown,
  ) {
    super(
      status === 0
        ? '网络连接失败，请检查网络后重试'
        : status === 404
          ? '内容已不可用'
          : status === 503
            ? '服务暂时不可用，请稍后重试'
            : '请求失败，请稍后重试',
    )
    this.info =
      detail && !Array.isArray(detail) && typeof detail === 'object'
        ? (detail as Record<string, unknown>)
        : {}
    this.code = typeof detail === 'string' ? detail : String(this.info.code ?? '')
    this.fields = Array.isArray(detail)
      ? detail.flatMap((d) =>
          Array.isArray(d?.loc)
            ? [d.loc.filter((key: string) => !['body', 'query', 'path'].includes(key)).join('.')]
            : [],
        )
      : []
  }
}

export function readResponse<T>(status: number, data: unknown): T {
  if (status < 200 || status >= 300) throw new ApiError(status, (data as { detail?: unknown })?.detail)
  if (!data || typeof data !== 'object') throw new ApiError(status, 'invalid_response')
  return data as T
}

export type ParametersFor<T> = (T extends { parameters: { path: infer P } }
  ? { params: P }
  : { params?: never }) &
  (T extends { parameters: { query: infer Q } }
    ? { query: Q }
    : T extends { parameters: { query?: infer Q } }
      ? { query?: Q }
      : { query?: never })

export type RequestBody<T> = T extends { requestBody: { content: { 'application/json': infer B } } }
  ? { body: B }
  : T extends { requestBody: { content: { 'multipart/form-data': unknown } } }
    ? { body: FormData }
    : T extends { requestBody?: { content: { 'application/json': infer B } } }
      ? { body?: B }
      : { body?: never }

export function requireReady(value: Record<string, string>) {
  if (value.status !== 'ready') throw new ApiError(503)
  return value
}
