import { useEffect, useState } from 'react'
import { View } from '@tarojs/components'
import { useResource } from '../../../../shared/resource'
import { get } from '../../api'
import { Page, Choices, State, Photo, More, usePageData } from '../../ui'
import { Tap } from '../../platform'
import { usePaged } from '../../paging'
import Byline from '../../Byline'

export default function NewsPage() {
  return (
    <Page tab="news">
      <News />
    </Page>
  )
}
function News() {
  const [id, setId] = useState('all')
  const nav = useResource('categories', (scope) => get('/v1/news/categories', { scope }))
  const list = usePaged(
    id,
    (offset, limit, scope) => get('/v1/news', { scope, query: { category_id: id, offset, limit } }),
    15,
  )
  const show = usePageData(nav.reload, list.reload)
  useEffect(() => {
    if (nav.data && !nav.data.items.some((c) => c.id === id)) setId('all')
  }, [nav.data, id])
  return (
    <>
      <View className="h1">行业资讯</View>
      <State result={nav} />
      {nav.data && (
        <Choices
          selected={id}
          onChange={setId}
          items={nav.data.items.map((c) => ({ key: c.id, name: c.name }))}
        />
      )}
      <State result={list} />
      {list.data?.items.length === 0 && <View className="empty">暂无上架资讯</View>}
      <View className="stories">
        {list.data?.items.map((s, i) => (
          <Tap
            id={'story-' + s.id}
            key={s.id}
            className={'story' + (!i ? ' featured' : '')}
            onClick={() => show('article', 'story-' + s.id, { id: s.id })}
          >
            <Photo
              src={s.cover}
              fallbacks={s.image_fallbacks}
              alt={s.alt || s.title}
              className="cover"
            />
            <View className="storyText">
              <View className="h2">{s.title}</View>
              {s.summary && <View className="excerpt">{s.summary}</View>}
              <Byline story={s} />
            </View>
          </Tap>
        ))}
      </View>
      <More list={list} />
    </>
  )
}
