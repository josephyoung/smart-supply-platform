import { useState, useEffect } from 'react'
import { Button, Empty, Select, Tabs } from 'antd'
import { RightOutlined } from '@ant-design/icons'
import {
  beijing,
  priceRange,
  visibleQuote,
  quoteNeedsRefresh,
  conditions,
  refreshText,
} from '../../../shared/format'
import { useResource } from '../../../shared/resource'
import { consoleApi as api } from '../api'
import { useRefresh } from '../hooks'
import { Feedback, LinkButton, Records } from '../ui'
import { reason } from '../tasks/results'
import { readDirectory, statusText, type Rule, type OwnerReference } from './pricing'
import { Exchange } from './Exchange'
import { Archive, NewRegion, ReferenceForm, RuleForm } from './RegionalForms'
import History from './History'

type Props = { selected: string; select: (sku: string) => void; manage: (name: string) => void }
export default function Rates({ selected, select, manage }: Props) {
  const [tab, setTab] = useState('prices')
  const [modal, setModal] = useState<'new' | 'rules' | 'manual'>()
  const [archive, setArchive] = useState<Rule>()
  const [history, setHistory] = useState<OwnerReference>()
  const directory = useResource('directory', (scope) =>
    readDirectory((offset, limit) =>
      api('get', '/admin/products', { query: { offset, limit }, scope }),
    ),
  )
  const rules = useResource('rules', (scope) =>
    api('get', '/admin/market-rules', { scope, query: { include_archived: true } }),
  )
  const { items = [], day, groups = [] } = directory.data ?? {}
  const product = items.find((p) => p.sku === selected) ?? items[0]
  const sku = product?.sku
  const refs = useResource(sku ? JSON.stringify([sku, product.model_revision]) : null, (scope) =>
    api('get', '/admin/products/{sku}/references', { params: { sku }, scope }),
  )
  const reload = () => {
    rules.reload()
    refs.reload()
    directory.reload()
  }
  useRefresh(reload)
  const close = () => setModal(undefined)
  const active = rules.data?.items.filter((r) => !r.archived) ?? []
  const labels = Object.fromEntries((rules.data?.items ?? []).map((r) => [r.region, r.label]))
  const rows = refs.data?.map(visibleQuote)
  const modelKey = JSON.stringify([sku, product?.model_revision])
  useEffect(() => {
    setModal(undefined)
    setHistory(undefined)
  }, [modelKey])
  useEffect(() => {
    if (
      history &&
      rules.data &&
      !rules.data.items.some((r) => !r.archived && r.region === history.region)
    )
      setHistory(undefined)
  }, [history, rules.data])
  return (
    <>
      <Feedback result={directory} />
      {day && <Exchange day={day} key={day} updated={refs.reload} />}
      <section className="surface">
        <Tabs
          activeKey={tab}
          className="tabBar"
          onChange={setTab}
          items={[
            { key: 'prices', label: '全球参考价' },
            { key: 'rules', label: '区域管理' },
          ]}
        />
        {tab === 'prices' && (
          <>
            <div className="toolbar">
              <div className="tools models">
                <label htmlFor="model">型号</label>
                <Select
                  id="model"
                  value={sku}
                  placeholder="暂无启用型号"
                  className="modelSelect"
                  showSearch={{ optionFilterProp: 'label' }}
                  options={groups}
                  onChange={select}
                />
                <LinkButton disabled={!product} onClick={() => manage(product.name)}>
                  管理型号 <RightOutlined aria-hidden />
                </LinkButton>
              </div>
              <div className="tools">
                <Button type="primary" disabled={!rows?.length} onClick={() => setModal('manual')}>
                  手动录入
                </Button>
              </div>
            </div>
            {!product && directory.data && <Empty description="请先在商品与报价管理中启用型号" />}
            <Feedback result={refs} />
            {product && rows && (
              <Records
                rows={rows}
                id={(r) => r.region}
                loading={refs.loading}
                columns={[
                  {
                    title: '区域',
                    render: (r) => (
                      <>
                        <b>{r.label}</b>
                        <div className="quiet">
                          {quoteNeedsRefresh(r) ? '待更新' : statusText[r.status]}
                        </div>
                        {refreshText(r) && <div className="quiet">{refreshText(r)}</div>}
                        {r.failure && <div className="danger">{reason(r.failure.reason)}</div>}
                      </>
                    ),
                  },
                  {
                    title: '参考价（USD）',
                    num: true,
                    render: (r) => (
                      <>
                        <div>{priceRange(r.reference_usd, r.reference_usd_max)}</div>
                        {r.original_currency && !['USD', 'CNY'].includes(r.original_currency) && (
                          <small>
                            {r.original_currency} {priceRange(r.original_amount, r.original_amount_max)}
                          </small>
                        )}
                        {r.conversion_status === 'missing_cross_rate' && (
                          <div className="quiet">缺交叉汇率</div>
                        )}
                      </>
                    ),
                  },
                  {
                    title: '参考价（CNY）',
                    num: true,
                    render: (r) => (
                      <>
                        {priceRange(r.reference_cny, r.reference_cny_max)}
                        {r.conversion_status === 'missing_fx' && (
                          <div className="quiet">缺当日汇率</div>
                        )}
                      </>
                    ),
                  },
                  {
                    title: '来源与时间（北京）',
                    render: (r) => (
                      <>
                        {r.source_url && /^https?:\/\//.test(r.source_url) ? (
                          <a target="_blank" rel="noopener noreferrer" href={r.source_url}>
                            {r.merchant || '原始来源'}
                          </a>
                        ) : (
                          r.merchant || '暂无'
                        )}
                        {r.source_quoted_at && <div className="quiet">报价日 {r.source_quoted_at}</div>}
                        <div className="quiet">采集　{beijing(r.collected_at)}</div>
                        <div className="quiet">到期　{beijing(r.expires_at)}</div>
                        <details>
                          <summary>报价条件与版本</summary>
                          {conditions(r)} {r.unit}
                          <p>
                            型号 v{product.model_revision} · 当前规则 v{r.rule_version} · 报价规则{' '}
                            {r.quote_rule_version ?? '暂无'}
                          </p>
                          {r.market_sample && (
                            <div>
                              补充样本
                              <pre className="evidence">{JSON.stringify(r.market_sample, null, 2)}</pre>
                            </div>
                          )}
                        </details>
                      </>
                    ),
                  },
                  {
                    title: '操作',
                    actions: true,
                    render: (r) => <LinkButton onClick={() => setHistory(r)}>报价历史</LinkButton>,
                  },
                ]}
              />
            )}
          </>
        )}
        {tab === 'rules' && (
          <>
            <div className="toolbar">
              <h2>区域管理</h2>
              <Button onClick={() => setModal('new')}>新增区域</Button>
              <Button type="primary" disabled={!rules.data} onClick={() => setModal('rules')}>
                编辑区域
              </Button>
            </div>
            <Feedback result={rules} />
            {rules.data && (
              <Records
                rows={active}
                id={(r) => r.region}
                columns={[
                  {
                    title: '区域',
                    render: (r) => (
                      <>
                        <b>{r.label}</b>
                        <div className="quiet">{r.region}</div>
                      </>
                    ),
                  },
                  {
                    title: '采集要求',
                    render: (r) => <div className="pre">{r.instruction || '未配置'}</div>,
                    width: '38%',
                  },
                  { title: '有效期', render: (r) => r.valid_hours + ' 小时' },
                  { title: '排序', render: (r) => r.sort },
                  { title: '版本', render: (r) => 'v' + r.version },
                  {
                    title: '操作',
                    render: (r) => <LinkButton onClick={() => setArchive(r)}>归档</LinkButton>,
                  },
                ]}
              />
            )}
          </>
        )}
        {tab === 'rules' && rules.data?.items.some((r) => r.archived) && (
          <div className="pad">
            <h3>已归档区域</h3>
            {rules.data.items
              .filter((r) => r.archived)
              .map((r) => (
                <div key={r.region} className="tools">
                  {r.label}（{r.region}）<LinkButton onClick={() => setArchive(r)}>恢复</LinkButton>
                </div>
              ))}
          </div>
        )}
        {archive && <Archive row={archive} close={() => setArchive(undefined)} done={reload} />}
        {modal === 'new' && <NewRegion close={close} done={reload} />}
      </section>
      {modal === 'manual' && product && rows?.length && (
        <ReferenceForm name={product.name} rows={rows} close={close} done={refs.reload} />
      )}
      {modal === 'rules' && rules.data && <RuleForm rows={active} close={close} done={reload} />}
      {history && (
        <History
          sku={history.sku}
          region={history.region}
          label={labels[history.region]}
          name={product?.name}
          close={() => setHistory(undefined)}
        />
      )}
    </>
  )
}
