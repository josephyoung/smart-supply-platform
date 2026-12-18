import Taro from '@tarojs/taro'
import { ApiError, readResponse, requireReady, urlFor } from '../../shared/http'
import type { Models, Operation, Output, ParametersFor, Path } from '../../shared/http'
import type { Scope } from '../../shared/resource'
export type { Models }

type PublicPath = Extract<Path, `/v1/${string}` | '/health/ready'>
export async function get<P extends PublicPath>(
  path: P,
  options: ParametersFor<Operation<P, 'get'>> & { scope?: Scope },
): Promise<Output<Operation<P, 'get'>>> {
  const task = Taro.request({
    url: __PUBLIC_ORIGIN__ + urlFor(path, options.params, options.query),
    method: 'GET',
    timeout: 15000,
    header: { Accept: 'application/json' },
  })
  const unbind = options.scope?.onCancel(() => task.abort?.())
  try {
    const response = await task
    return readResponse(response.statusCode, response.data)
  } catch (e) {
    throw e instanceof ApiError ? e : new ApiError(0)
  } finally {
    unbind?.()
  }
}
let boot: Promise<Record<string, string>> | undefined
export function ready() {
  return (boot ??= get('/health/ready', {})
    .then(requireReady)
    .catch((e) => {
      boot = undefined
      throw e
    }))
}
