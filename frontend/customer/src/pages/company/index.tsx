import { useState } from 'react'
import { Text, View } from '@tarojs/components'
import { events, type EventType } from '../../../../shared/format'
import { useResource } from '../../../../shared/resource'
import { get, type Models } from '../../api'
import { Choices, Icon, Page, Photo, State, usePageData } from '../../ui'
import { Sheet, Tap } from '../../platform'
import Content from '../../platform/Content'
import { paths, type IconName } from '../../icons'
import './company.css'

type Entry = Models['Section']
type Open = { section: 'credentials' | 'exhibitions'; entry: Entry }
function symbol(name: string | null, fallback?: IconName) {
  const icon = name && Object.prototype.hasOwnProperty.call(paths, name) ? (name as IconName) : fallback
  if (icon) return <Icon name={icon} size={fallback ? 27 : 20} />
  return null
}

export default function CompanyPage() {
  return (
    <Page tab="company">
      <Company />
    </Page>
  )
}
function Company() {
  const [type, setType] = useState('')
  const [open, setOpen] = useState<Open>()
  const board = useResource('company', (scope) => get('/v1/company', { scope }))
  const timeline = useResource(type || null, (scope) =>
    get('/v1/company/exhibitions', { scope, query: { type: type as EventType } }),
  )
  usePageData(board.reload, timeline.reload)
  const data = board.data
  const items = type ? timeline.data?.items : data?.exhibitions
  return (
    <>
      <State result={board} />
      {data && (
        <View className="companyGrid">
          <View className="panel about">
            <View className="h2">企业简介</View>
            {data.intro.html ? (
              <Content html={data.intro.html} />
            ) : (
              <View className="hint">暂无企业简介</View>
            )}
          </View>
          <View className="panel strengths">
            <View className="h2">企业优势</View>
            {data.strengths.length === 0 && <View className="hint">暂无企业优势</View>}
            <View className="strengthList">
              {data.strengths.map((s) => (
                <View className="strength" key={s.id}>
                  {s.cover && <Photo src={s.cover} alt={s.title} className="strengthCover" zoom />}
                  <View className="strengthBody">
                    <View className="h3">
                      {symbol(s.icon)}
                      <Text>{s.title}</Text>
                    </View>
                    <Content html={s.html} />
                  </View>
                </View>
              ))}
            </View>
          </View>
          <View className="panel credentials">
            <View className="sectionTitle">
              <Text className="h2">荣誉资质</Text>
              <Text className="hint">共 {data.counts.credentials} 项</Text>
            </View>
            {data.credentials.length === 0 && <View className="hint">暂无荣誉资质</View>}
            <View className="certList">
              {data.credentials.map((item) => (
                <Tap
                  key={item.id}
                  className="certificate"
                  onClick={() => setOpen({ section: 'credentials', entry: item })}
                >
                  {symbol(item.icon, 'award')}
                  <Text>{item.title}</Text>
                  <View className="arrow">
                    <Icon name="right" size={13} color="#71918a" />
                  </View>
                </Tap>
              ))}
            </View>
          </View>
          <View className="panel exhibitions">
            <View className="h2">参展动态</View>
            <Choices
              selected={type}
              items={['', ...events].map((value) => ({ key: value, name: value || '全部' }))}
              onChange={setType}
            />
            <State result={timeline} />
            {items?.length === 0 && <View className="hint">暂无参展动态</View>}
            <View className="timeline">
              {items?.map((item) => (
                <Tap
                  key={item.id}
                  className="event"
                  onClick={() => setOpen({ section: 'exhibitions', entry: item })}
                >
                  <View className="eventText">
                    <Text className="time">{item.date}</Text>
                    <Text className="h3">{item.title}</Text>
                    <Text className="place">
                      {item.type} · {item.place}
                    </Text>
                  </View>
                  <Icon name="right" size={16} color="#647676" />
                </Tap>
              ))}
            </View>
          </View>
          <View className="panel overview">
            <View className="h2">业务概况</View>
            {data.overview.html ? (
              <Content html={data.overview.html} />
            ) : (
              <View className="hint">暂无业务概况</View>
            )}
          </View>
        </View>
      )}
      {open && <EntrySheet {...open} close={() => setOpen(undefined)} reload={board.reload} />}
    </>
  )
}

function EntrySheet({
  entry,
  section,
  close,
  reload,
}: Open & { close: () => void; reload: () => void }) {
  const result = useResource(section + entry.id, (scope) =>
    get('/v1/company/{section}/{ident}', {
      scope,
      params: { section, ident: entry.id },
    }),
  )
  usePageData(result.reload)
  const item = result.data
  return (
    <Sheet
      title={item?.title ?? entry.title}
      onClose={() => {
        if (result.error?.status === 404) reload()
        close()
      }}
    >
      <State result={result} unavailable={<Text>该内容已不可用</Text>} />
      {item && (
        <>
          {item.date && (
            <View className="eventMeta">
              {item.date} · {item.type} · {item.place}
            </View>
          )}
          <Content html={item.html} />
        </>
      )}
    </Sheet>
  )
}
