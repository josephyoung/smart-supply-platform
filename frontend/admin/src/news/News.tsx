import { useEffect, useState } from 'react'
import { Button, Select, Tabs } from 'antd'
import { publicationText } from '../../../shared/format'
import { useResource } from '../../../shared/resource'
import { consoleApi as api } from '../api'
import { useRefresh } from '../hooks'
import { Feedback, LinkButton, Pager, Records, Status } from '../ui'
import { Tasks, RunNotice, StartRun } from '../tasks/Tasks'
import { useRuns } from '../tasks/useRuns'
import ArticleDialog, { ArticleForm, type Detail } from './ArticleDialog'
import Categories from './Categories'
import Sources from './Sources'
import './news.css'

const size = 20
export default function News() {
  const [tab, setTab] = useState('list')
  const [category, setCategory] = useState('all')
  const [visibility, setVisibility] = useState('all')
  const [order, setOrder] = useState<'desc' | 'asc'>('desc')
  const [page, setPage] = useState(1)
  const [detail, setDetail] = useState<Detail | { mode: 'create' }>()
  const [source, setSource] = useState<string>()
  const categories = useResource('categories', (scope) =>
    api('get', '/admin/news-categories', { scope }),
  )
  const preview = useResource('preview', (scope) =>
    api('get', '/admin/news-categories/preview', { scope }),
  )
  const sources = useResource('sources', (scope) => api('get', '/admin/news-sources', { scope }))
  const list = useResource(JSON.stringify([category, visibility, order, page]), (scope) =>
    api('get', '/admin/news', {
      scope,
      query: {
        category_id: category,
        visible: visibility === 'all' ? undefined : visibility === 'visible',
        order,
        limit: size,
        offset: (page - 1) * size,
      },
    }),
  )
  const rows = categories.data?.items ?? []
  const sourceRows = sources.data?.items ?? []
  const options = sourceRows.filter((r) => r.enabled).map((r) => ({ label: r.name, value: r.id }))
  const refresh = () => {
    list.reload()
    categories.reload()
    preview.reload()
  }
  const runs = useRuns('news', refresh)
  useRefresh(refresh, sources.reload)
  useEffect(() => {
    if (
      categories.data &&
      !['all', 'unclassified'].includes(category) &&
      !categories.data.items.some((c) => c.id === category)
    ) {
      setCategory('all')
      setPage(1)
    }
  }, [categories.data, category])
  useEffect(() => {
    if (list.data && page > 1 && list.data.total <= (page - 1) * size)
      setPage(Math.max(1, Math.ceil(list.data.total / size)))
  }, [page, list.data])
  const filters = [
    { label: '全部分类', value: 'all' },
    { label: '待分类', value: 'unclassified' },
    ...rows.map((c) => ({ value: c.id, label: c.name + (c.enabled ? '' : '（已停用）') })),
  ]
  return (
    <section className="surface">
      <Tabs
        className="tabBar"
        activeKey={tab}
        onChange={setTab}
        items={[
          { key: 'list', label: '资讯列表' },
          { key: 'categories', label: '资讯分类' },
          { key: 'sources', label: '资讯来源' },
          { key: 'tasks', label: '采集任务' },
        ]}
      />
      {tab !== 'tasks' && <RunNotice runs={runs} open={() => setTab('tasks')} />}
      {tab === 'list' && (
        <>
          <div className="toolbar">
            <div className="tools newsFilters">
              <Select
                aria-label="按分类筛选"
                options={filters}
                value={category}
                onChange={(v) => {
                  setPage(1)
                  setCategory(v)
                }}
              />
              <Select
                aria-label="展示状态"
                value={visibility}
                onChange={(v) => {
                  setPage(1)
                  setVisibility(v)
                }}
                options={[
                  { value: 'all', label: '全部状态' },
                  { value: 'visible', label: '展示中' },
                  { value: 'hidden', label: '已下架' },
                ]}
              />
              <Button
                onClick={() => {
                  setOrder(order === 'asc' ? 'desc' : 'asc')
                  setPage(1)
                }}
              >
                发布时间 {order === 'desc' ? '↓' : '↑'}
              </Button>
            </div>
            <div className="tools">
              <Button disabled={!options.length} onClick={() => setSource(options[0].value)}>
                抓取资讯
              </Button>
              <Button type="primary" onClick={() => setDetail({ mode: 'create' })}>
                新增资讯
              </Button>
            </div>
          </div>
          {!options.length && sources.data && (
            <div className="prompt quiet">暂无可用的抓取来源，仍可手动新增资讯。</div>
          )}
          {categories.error && <Feedback result={categories} />}
          {sources.error && <Feedback result={sources} />}
          <Feedback result={list} />
          {list.data && (
            <>
              <Records
                rows={list.data.items}
                id={(r) => r.id}
                loading={list.loading}
                empty="暂无匹配的资讯"
                columns={[
                  {
                    title: '标题与标签',
                    render: (r) => (
                      <>
                        <b>{r.title}</b>
                        <div className="keywords">
                          {r.tags.map((t) => (
                            <span key={t}># {t}</span>
                          ))}
                        </div>
                      </>
                    ),
                  },
                  { title: '主分类', render: (r) => r.category_name },
                  { title: '来源', render: (r) => r.source_name },
                  { title: '发布时间', render: (r) => publicationText(r) },
                  {
                    title: '状态',
                    render: (r) => <Status active={r.visible} on="展示中" off="已下架" />,
                  },
                  {
                    title: '操作',
                    actions: true,
                    render: (r) => (
                      <div className="actions">
                        <LinkButton onClick={() => setDetail({ mode: 'view', id: r.id })}>
                          查看
                        </LinkButton>
                        <LinkButton onClick={() => setDetail({ mode: 'edit', id: r.id })}>
                          编辑
                        </LinkButton>
                        <LinkButton
                          danger={r.visible}
                          onClick={() =>
                            setDetail({ mode: 'visibility', id: r.id, visible: !r.visible })
                          }
                        >
                          {r.visible ? '下架' : '上架'}
                        </LinkButton>
                      </div>
                    ),
                  },
                ]}
              />
              <Pager page={page} setPage={setPage} size={size} total={list.data.total} />
            </>
          )}
        </>
      )}
      {tab === 'categories' && (
        <>
          <Feedback result={categories} />
          <Feedback result={preview} />
          {categories.data && (
            <Categories
              rows={rows}
              preview={preview.data?.items ?? []}
              refresh={refresh}
              drill={(id) => {
                setCategory(id)
                setVisibility('all')
                setPage(1)
                setTab('list')
              }}
            />
          )}
        </>
      )}
      {tab === 'sources' && (
        <>
          <Feedback result={sources} />
          {sources.data && <Sources rows={sourceRows} start={setSource} refresh={sources.reload} />}
        </>
      )}
      {tab === 'tasks' && (
        <Tasks
          reload={sources.reload}
          runs={runs}
          targets={Object.fromEntries(sourceRows.map((r) => [r.id, r.name]))}
        />
      )}
      {source && (
        <StartRun
          kind="news"
          preset={source}
          close={() => setSource(undefined)}
          runs={runs}
          options={options}
          reload={sources.reload}
        />
      )}
      {detail?.mode === 'create' ? (
        <ArticleForm
          categories={rows}
          initialCategory={rows.find((r) => r.enabled && r.id === category)?.id}
          close={() => setDetail(undefined)}
          refresh={refresh}
          onCreated={(item) => {
            if (category !== (item.category_id ?? 'unclassified')) setCategory('all')
            if (visibility === 'visible') setVisibility('all')
            setPage(1)
            setOrder('desc')
          }}
        />
      ) : (
        detail && (
          <ArticleDialog
            {...detail}
            categories={rows}
            close={() => setDetail(undefined)}
            refresh={refresh}
          />
        )
      )}
    </section>
  )
}
