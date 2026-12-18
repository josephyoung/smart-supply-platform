import { useEffect, useRef, useState, type PropsWithChildren, type ReactNode } from 'react'
import Taro, { useDidHide, useDidShow, usePageScroll, useReachBottom } from '@tarojs/taro'
import { View, Text } from '@tarojs/components'
import { today } from '../../shared/format'
import { urlFor, type QueryValues } from '../../shared/http'
import { useResource, type Resource } from '../../shared/resource'
import { ready } from './api'
import { paths, type IconName } from './icons'
import { candidates } from './media'
import { Tap, Picture, Sheet, native, preview, focusItem, onResume } from './platform'

const tabs = [
  ['market', '行情', 'market'],
  ['news', '资讯', 'news'],
  ['company', '企业', 'building'],
  ['services', '我的', 'person'],
] as const
type Tab = (typeof tabs)[number][0]
const pathFor = (page: string) => '/pages/' + page + '/index'
export const goTab = (page: Tab) => Taro.redirectTo({ url: pathFor(page) })
export function back(page: Tab) {
  if (Taro.getCurrentPages().length > 1) void Taro.navigateBack()
  else void goTab(page)
}

export function Icon({
  name,
  size = 20,
  color = '#00886c',
}: {
  name: IconName
  size?: number
  color?: string
}) {
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="${color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`
  return (
    <View
      className="glyph"
      aria-hidden
      style={{
        width: size + 'px',
        height: size + 'px',
        backgroundImage: 'url("data:image/svg+xml,' + encodeURIComponent(svg) + '")',
      }}
    />
  )
}

export function Photo({
  src,
  alt,
  fallbacks = [],
  mode = 'aspectFill',
  zoom = false,
  className = '',
}: {
  src?: string | null
  alt: string
  fallbacks?: string[]
  mode?: 'aspectFit' | 'aspectFill' | 'widthFix'
  zoom?: boolean
  className?: string
}) {
  const urls = candidates([src, ...fallbacks], __PUBLIC_ORIGIN__)
  return <PhotoSequence key={urls.join('|')} {...{ urls, alt, mode, zoom, className }} />
}
function PhotoSequence({
  urls,
  alt,
  mode,
  zoom,
  className,
}: {
  urls: string[]
  alt: string
  mode: 'aspectFit' | 'aspectFill' | 'widthFix'
  zoom: boolean
  className: string
}) {
  const [index, setIndex] = useState(0)
  const [viewer, setViewer] = useState(false)
  const url = urls[index]
  const image = url ? (
    <Picture key={url} url={url} mode={mode} alt={alt} onError={() => setIndex(index + 1)} />
  ) : (
    <View className="imageFallback">
      <Icon name="shield" size={24} />
      <Text>{alt}</Text>
    </View>
  )
  if (!zoom || !url) return <View className={'photo ' + className}>{image}</View>
  return (
    <View className={'photo ' + className}>
      <Tap
        className="zoom"
        label={'放大' + alt}
        onClick={() => (native ? preview(url) : setViewer(true))}
      >
        {image}
        <View className="zoomIcon">
          <Icon name="zoom" />
        </View>
      </Tap>
      {viewer && (
        <Sheet title={alt} viewer onClose={() => setViewer(false)}>
          <Picture
            url={url}
            alt={alt}
            mode="aspectFit"
            onError={() => {
              setViewer(false)
              setIndex(index + 1)
            }}
          />
        </Sheet>
      )}
    </View>
  )
}

export function State({
  result,
  unavailable,
  children,
}: {
  result: Resource<unknown>
  unavailable?: ReactNode
  children?: ReactNode
}) {
  const { error, data, loading, reload } = result
  if (error?.status === 404 && unavailable) return <View className="empty">{unavailable}</View>
  if (error)
    return (
      <View className="empty">
        <Text>{error.message}</Text>
        <Tap className="again" onClick={reload}>
          重试
        </Tap>
      </View>
    )
  if (!data && loading)
    return (
      <View className="empty" aria-live="polite">
        加载中…
      </View>
    )
  return <>{children}</>
}

export function Choices({
  items,
  selected,
  onChange,
}: {
  items: { key: string; name: string }[]
  selected: string
  onChange: (value: string) => void
}) {
  return (
    <View className="choices">
      {items.map(({ key, name }) => (
        <Tap
          key={key}
          className={'choice' + (selected === key ? ' selected' : '')}
          pressed={selected === key}
          onClick={() => onChange(key)}
          label={name}
        >
          <Text className="pill">
            {name === 'Ada Lovelace' ? (
              <>
                Ada<Text className="longSeries"> Lovelace</Text>
              </>
            ) : (
              name
            )}
          </Text>
        </Tap>
      ))}
    </View>
  )
}

export function More({
  list,
}: {
  list: { loading: boolean; hasMore: boolean; more: () => void; error?: unknown }
}) {
  useReachBottom(() => {
    if (!list.error) list.more()
  })
  if (!list.hasMore || list.error) return null
  return (
    <Tap className="more" onClick={list.more} disabled={list.loading}>
      {list.loading ? '加载中…' : '加载更多'}
    </Tap>
  )
}

// 详情使用原生页面栈。列表保留已读页和查询条件，返回后重读同一范围。
export function usePageData(...reloads: Array<() => void>) {
  const hidden = useRef(false)
  const pending = useRef<{ id: string; top: number }>()
  const top = useRef(0)
  const current = useRef(reloads)
  current.current = reloads
  usePageScroll((e) => {
    top.current = e.scrollTop
  })
  const refresh = () => {
    if (!hidden.current) current.current.forEach((fn) => fn())
  }
  useDidHide(() => {
    hidden.current = true
  })
  useDidShow(() => {
    if (!hidden.current && !pending.current) return
    hidden.current = false
    refresh()
    const restore = pending.current
    pending.current = undefined
    if (restore)
      Taro.nextTick(() => {
        void Taro.pageScrollTo({ scrollTop: restore.top, duration: 0 })
        focusItem(restore.id)
      })
  })
  useEffect(() => {
    let date = today()
    const timer = setInterval(() => {
      if (today() !== date) {
        date = today()
        refresh()
      }
    }, 15000)
    const unsubscribe = onResume(refresh)
    return () => {
      clearInterval(timer)
      unsubscribe()
    }
  }, [])
  return (route: string, id: string, query: QueryValues) => {
    pending.current = { id, top: top.current }
    void Taro.navigateTo({ url: urlFor(pathFor(route), {}, query) })
  }
}

export function Page({ tab, title, children }: PropsWithChildren<{ tab: Tab; title?: string }>) {
  const boot = useResource('ready', ready)
  const [showTop, setShowTop] = useState(false)
  usePageScroll((e) => setShowTop(e.scrollTop > 360))
  return (
    <View className={`screen ${tab}Page ${title ? 'detail' : ''} ${native ? 'mini' : 'web'}`}>
      <View className="header">
        <View className="shell top">
          {!native &&
            (title ? (
              <>
                <Tap className="back round" label="返回" onClick={() => back(tab)}>
                  <Icon name="left" color="#172928" />
                </Tap>
                <Text className="subtitle">{title}</Text>
              </>
            ) : (
              <View className="brand">
                <View className="logo" />
                智能供应链平台
              </View>
            ))}
          {!title && (
            <View className="nav">
              {tabs.map(([key, name, icon]) => (
                <Tap
                  key={key}
                  className={'navItem' + (tab === key ? ' active' : '')}
                  pressed={tab === key}
                  onClick={() => {
                    if (tab !== key) void goTab(key)
                  }}
                >
                  <Icon name={icon} size={22} color={tab === key ? '#00886c' : '#647676'} />
                  {name}
                </Tap>
              ))}
            </View>
          )}
        </View>
      </View>
      <View className="shell main">
        <State result={boot}>{boot.data && children}</State>
      </View>
      {showTop && (
        <Tap
          className="round toTop"
          label="返回顶部"
          onClick={() => void Taro.pageScrollTo({ scrollTop: 0, duration: 240 })}
        >
          <Icon name="up" />
        </Tap>
      )}
    </View>
  )
}
