// A compact DOM view of a public page already fetched by pi-web-access.
// Keep the source labels intact so Pi can distinguish publication, edit and event dates.
import { DOMParser, parseHTML } from 'linkedom'

function feedView(url, xml, size) {
  const doc = new DOMParser().parseFromString(xml, "application/xml")
  const nodes = [...doc.querySelectorAll("item, entry")]
  const entries = []
  let length = 0
  for (const node of nodes) {
    const link = node.querySelector('link[rel="alternate"], link:not([rel])')
    const target = link?.getAttribute("href") || link?.textContent.trim()
    const entry = {
      title: node.querySelector('title')?.textContent.trim(),
      url: target && URL.canParse(target, url) ? new URL(target, url).href : target,
      pubDate: node.querySelector('pubDate')?.textContent.trim(),
      published: node.querySelector('published')?.textContent.trim(),
      updated: node.querySelector('updated')?.textContent.trim(),
    }
    length += JSON.stringify(entry).length
    if (length > size && entries.length) break
    entries.push(entry)
  }
  return {url, entries, entryCount:nodes.length}
}

export function pageView(url, html, size) {
  if (/<(?:rss|feed|rdf:RDF)\b/i.test(html) && !/<html\b/i.test(html)) return feedView(url,html,size)
  const { document } = parseHTML(html)
  const all = (selector) => Array.from(document.querySelectorAll(selector))
  const absolute = (link, base = url) => {
    if (!link || !URL.canParse(link, base)) return null
    const target = new URL(link, base)
    return ["http:", "https:"].includes(target.protocol) ? target.href : null
  }
  const base = absolute(document.querySelector('base[href]')?.getAttribute("href")) || url
  const canonical = absolute(document.querySelector('link[rel~="canonical"][href]')?.getAttribute("href"),base)
  const alternates = all('link[rel~="alternate"][hreflang][href],a[hreflang][href]')
    .map(node => ({lang:node.getAttribute("hreflang"),href:absolute(node.getAttribute("href"),base)}))
    .filter(item => item.href)
  const feeds = all('link[rel~="alternate"][href]').filter(node =>
    /^application\/(?:rss|atom)\+xml/i.test(node.getAttribute("type") || "")
  ).map(node => ({title:node.getAttribute("title"), href:absolute(node.getAttribute("href"),base)}))
  const meta = all('meta[content]').map((node) => [
    node.getAttribute('property') || node.getAttribute('name') || node.getAttribute('itemprop'),
    node.getAttribute('content').slice(0, 500),
  ]).filter(([key]) => key).slice(0, 60)
  const times = all('time').slice(0, 20).map(node => node.outerHTML.slice(0, 240))
  const structured = all('script[type="application/ld+json"]').slice(0, 6)
    .map(node => node.textContent.trim().slice(0, 1600))
  // Leave structured data and raw markup available separately. Do not join
  // hidden placeholders to adjacent visible text, e.g. two different prices.
  for (const node of all('script,style,svg,template,noscript,[hidden]')) node.remove()
  for (const node of all('[style]')) {
    if (/(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\s*(?:!important\s*)?(?:;|$)/i.test(node.getAttribute('style'))) node.remove()
  }
  const articles = all('article')
  const root = (articles.length === 1 && articles[0]) || document.querySelector('main') || document.body
  for (const node of root.querySelectorAll('td,th')) node.append(' ')
  const images = Array.from(root.querySelectorAll('img')).slice(0, 30).map(node => ({
    src: absolute(node.getAttribute('data-original') || node.getAttribute('data-src') ||
      node.getAttribute('data-lazy-src') || node.getAttribute('src'), base),
    alt: node.getAttribute('alt'),
    caption: node.closest('figure')?.querySelector('figcaption')?.textContent?.slice(0, 180),
  }))
  const links = Array.from(root.querySelectorAll('a[href]')).map(node => ({
    label: node.innerText.trim().slice(0, 140), href: absolute(node.getAttribute("href"), base),
  })).filter(item => item.href && item.label)
  const text = root.innerText.replace(/\s+/g, ' ').trim()
  return {
    url, title: document.title, canonical, alternates, meta, times, structured, images, feeds, text: text.slice(0, size),
    length: text.length, links: links.slice(0, Math.ceil(size / 220)), linkCount: links.length,
  }
}

// Limit the inline preview, not the source. Pi can page the original with
// responseId/urlIndex. Keep whole metadata entries and structured data strings.
export function pagePreview(view, budget) {
  if (view.error || JSON.stringify(view).length <= budget) return view
  const {url, title, canonical, length, entryCount, linkCount} = view
  const preview = {url, title, canonical, length, entryCount, linkCount, truncated:true}
  if (view.text) preview.text = view.text.slice(0, Math.floor(budget * 0.55))
  let remaining = budget - JSON.stringify(preview).length
  for (const key of ['entries','structured','times','meta','alternates','feeds','images','links']) {
    const items = view[key]
    if (!Array.isArray(items)) continue
    const seen = new Set()
    for (const item of items) {
      const value = JSON.stringify(item)
      if (seen.has(value)) continue
      seen.add(value)
      if (value.length + 16 > remaining) continue
      preview[key] ??= []
      preview[key].push(item)
      remaining -= value.length + 16
    }
  }
  if (view.text && remaining > 0) preview.text = view.text.slice(0, preview.text.length + remaining)
  return preview
}
