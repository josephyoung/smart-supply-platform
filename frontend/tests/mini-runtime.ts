/**
 * 在无 DOM、无 Buffer 的 JS 上下文执行打包的微信逻辑层。
 * 只适配本测试需要的原生接口。WXML/WXSS、微信安全域和手势仍须在微信端核验。
 */
import { readFileSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { createContext, runInContext } from 'node:vm'
import type { APIRequestContext } from '@playwright/test'

type Node = { sid: string; cl?: string; cn?: Node[]; v?: string; ariaLabel?: string; p4?: string }
type Page = {
  route: string
  data: { root: Node }
  setData: (patch: Record<string, unknown>, done?: () => void) => void
  onLoad: (params: Record<string, string>) => void
  onShow: () => void
  onReady: () => void
  onHide: () => void
  onUnload: () => void
  onPageScroll: (event: { scrollTop: number }) => void
  eh: (event: object) => void
}
type NativeCall = {
  url: string
  method?: string
  current: string
  scrollTop: number
  success: (res: unknown) => void
  complete?: (res: unknown) => void
}

function patchData(data: Page['data'], patch: Record<string, unknown>) {
  for (const [key, value] of Object.entries(patch)) {
    const parts = key.split(/[.[\]]+/).filter(Boolean)
    const prop = parts.pop()!
    let obj = data as Record<string, unknown>
    for (const p of parts) obj = obj[p] as Record<string, unknown>
    obj[prop] = value
  }
}
export function content(node: Node): string {
  return node.v ?? node.cn?.map(content).join('') ?? ''
}
function find(node: Node, cls: string): Node[] {
  const matched = node.cl?.split(' ').includes(cls) ? [node] : []
  return matched.concat(node.cn?.flatMap((child) => find(child, cls)) ?? [])
}

export function runMini(api: APIRequestContext) {
  const root = resolve('customer/dist/weapp')
  const modules = new Map<string, unknown>()
  const requests: string[] = []
  const images: string[] = []
  const navigation: string[] = []
  const scrolled: number[] = []
  const pages: Page[] = []
  let active: Page
  let app!: { onLaunch: (options: object) => void; onShow: (options: object) => void }
  const complete = (o: NativeCall, res = {}) => {
    o.success?.(res)
    o.complete?.(res)
  }
  const route = (o: NativeCall) => {
    navigation.push(o.url)
    complete(o)
  }
  const context = createContext({
    console,
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    getApp: () => app,
    getCurrentPages: () => pages,
    App: (config: typeof app) => {
      app = config
    },
    Page: (config: Page) => {
      active = config
    },
    wx: {
      getSystemInfoSync: () => ({ platform: 'ios', SDKVersion: '3.0.0', windowWidth: 375 }),
      canIUse: () => true,
      nextTick: (cb: () => void) => setTimeout(cb, 0),
      navigateTo: route,
      redirectTo: route,
      previewImage(o: NativeCall) {
        images.push(o.current)
        complete(o)
      },
      pageScrollTo(o: NativeCall) {
        scrolled.push(o.scrollTop)
        complete(o)
      },
      request(o: NativeCall) {
        requests.push(o.url)
        const url = new URL(o.url)
        if (!/^\/(?:v1\/|health\/ready$)/.test(url.pathname) || o.method !== 'GET')
          throw new Error('非公开请求')
        let stopped = false
        // 只将路径和查询发给临时测试站点，绝不访问构建环境里的远程服务。
        void api.get(url.pathname + url.search).then(async (res) => {
          const data = await res.json()
          if (!stopped) complete(o, { data, statusCode: res.status() })
        })
        return {
          abort() {
            stopped = true
          },
        }
      },
    },
  })
  context.global = context
  function load(file: string): unknown {
    if (modules.has(file)) return modules.get(file)
    const module = { exports: {} }
    modules.set(file, module.exports)
    const code = readFileSync(file, 'utf8')
    const fn = runInContext('(function(require,module,exports){' + code + '\n})', context, {
      filename: file,
    })
    fn((name: string) => load(resolve(dirname(file), name)), module, module.exports)
    modules.set(file, module.exports)
    return module.exports
  }
  function pop() {
    const page = pages.pop()!
    page.onHide()
    page.onUnload()
    if (pages.length) {
      active = pages.at(-1)!
      active.onShow()
    }
  }
  function open(path: string) {
    if (pages.length) active.onHide()
    const url = new URL(path, 'https://mini.invalid')
    const file = url.pathname.slice(1)
    if (!/^pages\/\w+\/index$/.test(file)) throw new Error(path)
    load(resolve(root, file + '.js'))
    active.route = file
    const page = active
    page.setData = (patch, done) => {
      patchData(page.data, patch)
      done?.()
    }
    pages.push(page)
    page.onLoad(Object.fromEntries(url.searchParams))
    page.onShow()
    page.onReady()
  }
  load(resolve(root, 'app.js'))
  app.onLaunch({ path: 'pages/market/index', query: {} })
  app.onShow({})
  return {
    requests,
    images,
    navigation,
    scrolled,
    open,
    pop,
    close() {
      while (pages.length) pop()
    },
    text: () => content(active.data.root),
    nodes: (cls: string) => find(active.data.root, cls),
    scroll: (scrollTop: number) => active.onPageScroll({ scrollTop }),
    fire(node: Node, type = 'tap', detail: object = {}) {
      const target = { id: node.sid, dataset: { sid: node.sid } }
      const event = { type, detail, target, timeStamp: Date.now() }
      active.eh({ ...event, currentTarget: target })
      // 原生 tap 会逐层通知 bindtap 祖先，Taro 在最外层批量分发。
      if (type === 'tap')
        for (const cls of ['sheet', 'shade']) {
          const ancestor = find(active.data.root, cls).find((parent) =>
            find(parent, 'round').includes(node),
          )
          if (ancestor)
            active.eh({ ...event, currentTarget: { id: ancestor.sid, dataset: { sid: ancestor.sid } } })
        }
    },
  }
}
