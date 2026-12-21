/// <reference types="vite/client" />

// 独立站直接访问根路径。共享域名时，后台 API 放在 console/api/ 下。
const base = import.meta.env?.BASE_URL ?? '/console/'
export const sitePrefix = base.replace(/\/console\/$/, '')
export const apiPrefix = sitePrefix ? base + 'api' : ''

export function mediaUrl(url: string) {
  return /^\/(assets|media)\//.test(url) ? sitePrefix + url : url
}
