import { useEffect, useState } from 'react'
import { Button, Input } from 'antd'
import { money } from '../../../shared/format'
import { useResource } from '../../../shared/resource'
import { consoleApi as api, type Models } from '../api'
import { useRefresh } from '../hooks'
import { Feedback, LinkButton, Pager, Records, Status } from '../ui'
import ImportDialog from './ImportDialog'
import ProductDialog, { type Mode } from './ProductDialog'

const size = 20
export default function Products({
  search,
  select,
}: {
  search: string
  select: (sku: string) => void
}) {
  const [q, setQuery] = useState(search)
  const [page, setPage] = useState(1)
  const [mode, setMode] = useState<{ type: Mode; sku?: string }>()
  const [importing, setImport] = useState(false)
  const list = useResource(
    JSON.stringify([q, page]),
    (scope) =>
      api('get', '/admin/products', {
        scope,
        query: { q: q.trim(), offset: (page - 1) * size, limit: size },
      }),
    q ? 220 : 0,
  )
  useRefresh(list.reload)
  const { data } = list
  useEffect(() => {
    if (data && page > 1 && data.total <= (page - 1) * size)
      setPage(Math.max(1, Math.ceil(data.total / size)))
  }, [data, page])
  function saved(row: Models['OwnerProduct']) {
    if (row.active) select(row.sku)
    if (!mode?.sku) {
      setQuery(row.name)
      setPage(1)
    } else if (search && q === search && q !== row.name) setQuery(row.name)
    list.reload()
  }
  return (
    <>
      <section className="surface">
        <div className="toolbar">
          <Input
            className="search"
            placeholder="搜索型号或系列"
            aria-label="搜索型号或系列"
            allowClear
            value={q}
            onChange={(e) => {
              setQuery(e.target.value)
              setPage(1)
            }}
          />
          <div className="tools">
            <Button onClick={() => setImport(true)}>批量导入</Button>
            <Button type="primary" onClick={() => setMode({ type: 'edit' })}>
              新增型号
            </Button>
          </div>
        </div>
        <Feedback result={list} />
        {data && (
          <>
            <Records
              rows={data.items}
              id={(r) => r.sku}
              loading={list.loading}
              empty="暂无匹配的型号"
              columns={[
                {
                  title: '型号',
                  render: (r) => (
                    <>
                      <div className="name">{r.name}</div>
                      <div className="tools quiet">
                        {r.series}
                        {!r.active && <Status active={false} />}
                      </div>
                    </>
                  ),
                },
                { title: '今日底价（CNY）', num: true, render: (r) => money(r.owner_floor_cny) },
                { title: '对客价（CNY）', num: true, render: (r) => money(r.platform_price_cny) },
                { title: '国内仓库存', num: true, render: (r) => r.domestic ?? '暂无' },
                { title: '海外仓库存', num: true, render: (r) => r.overseas ?? '暂无' },
                {
                  title: '操作',
                  actions: true,
                  render: (r) => (
                    <div className="actions">
                      <LinkButton onClick={() => setMode({ type: 'edit', sku: r.sku })}>
                        编辑
                      </LinkButton>
                      <LinkButton onClick={() => setMode({ type: 'daily', sku: r.sku })}>
                        底价与库存
                      </LinkButton>
                      <LinkButton onClick={() => setMode({ type: 'retail', sku: r.sku })}>
                        对客报价
                      </LinkButton>
                      <LinkButton
                        onClick={() => setMode({ type: 'active', sku: r.sku })}
                        danger={r.active}
                      >
                        {r.active ? '停用' : '启用'}
                      </LinkButton>
                    </div>
                  ),
                },
              ]}
            />
            <Pager page={page} total={data.total} size={size} setPage={setPage} />
          </>
        )}
      </section>
      {data && <p className="quiet businessDate">业务日　{data.day}（北京时间）</p>}
      {mode && (
        <ProductDialog
          mode={mode.type}
          sku={mode.sku}
          day={data?.day}
          close={() => setMode(undefined)}
          saved={saved}
          refresh={list.reload}
        />
      )}
      {importing && <ImportDialog close={() => setImport(false)} done={list.reload} />}
    </>
  )
}
