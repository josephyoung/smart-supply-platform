import { JSDOM } from 'jsdom'
const { window } = new JSDOM('<!doctype html><html><body></body></html>', {
  url: 'https://supply.test/',
})
for (const key of [
  'window',
  'document',
  'navigator',
  'HTMLElement',
  'Element',
  'SVGElement',
  'Node',
  'ShadowRoot',
  'MutationObserver',
  'getComputedStyle',
  'Event',
  'MouseEvent',
] as const) {
  Object.defineProperty(globalThis, key, { value: window[key], configurable: true })
}
window.matchMedia = (media: string) => ({
  matches: false,
  media,
  onchange: null,
  dispatchEvent: () => true,
  addListener() {},
  removeListener() {},
  addEventListener() {},
  removeEventListener() {},
})

const compute = window.getComputedStyle.bind(window)
window.getComputedStyle = (element) => compute(element)

import { after } from 'node:test'
Object.defineProperty(globalThis, 'getComputedStyle', {
  value: window.getComputedStyle,
  configurable: true,
})
// Ant Design 的表单、选择器和溢出组件各自创建一个浏览器消息通道。
const channels: MessageChannel[] = []
globalThis.MessageChannel = class extends MessageChannel {
  constructor() {
    super()
    channels.push(this)
  }
}
after(() => {
  channels.forEach(({ port1, port2 }) => {
    port1.close()
    port2.close()
  })
  window.close()
})
