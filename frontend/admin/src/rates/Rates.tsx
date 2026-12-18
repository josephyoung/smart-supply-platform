import { useState } from 'react'
import { Button, Empty, Select, Tabs } from 'antd'
import { RightOutlined } from '@ant-design/icons'
import { beijing, money, regions, type Region } from '../../../shared/format'
import { useResource } from '../../../shared/resource'
import { consoleApi as api } from '../api'
import { useRefresh } from '../hooks'
import { Feedback, LinkButton, Records, Status } from '../ui'
import { RunNotice, StartRun, Tasks, reason } from '../tasks/Tasks'
import { useRuns } from '../tasks/useRuns'
import { readDirectory, statusText, type OwnerReference } from './pricing'
import { Exchange } from './Exchange'
import { ReferenceForm, RuleForm } from './RegionalForms'
import History from './History'

type Props = { selected: string; select: (sku: string) => void; manage: (name: string) => void }
export default function Rates({ selected, select, manage }: Props) {
  const [tab, setTab] = useState('prices')
  const [modal, setModal] = useState<'rules' | 'manual' | 'run'>()
  const [history, setHistory] = useState<OwnerReference>()
  const directory = useResource('directory', (scope) =>
    readDirectory((offset, limit) =>
      api('get', '/admin/products', { query: { offset, limit }, scope }),
    ),
  )
  const rules = useResource('rules', (scope) => api('get', '/admin/market-rules', { scope }))
  const { items = [], day, groups = [] } = directory.data ?? {}
  const product = items.find((p) => p.sku === selected) ?? items[0]
  const sku = product?.sku
  const refs = useResource(sku ?? null, (scope) =>
    api('get', '/admin/products/{sku}/references', { params: { sku }, scope }),
  )
  const reload = () => {
    rules.reload()
    refs.reload()
    directory.reload()
  }
  const runs = useRuns('market', refs.reload)
  useRefresh(reload)
  const close = () => setModal(undefined)
  const options =
    rules.data?.items
      .filter((row) => row.enabled && row.configured)
      .map((r) => ({ value: r.region, label: r.label })) ?? []
  const rows = refs.data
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
            { key: 'rules', label: '抓取规则' },
            { key: 'tasks', label: '采集任务' },
          ]}
        />
        {tab !== 'tasks' && <RunNotice runs={runs} open={() => setTab('tasks')} />}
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
                <Button disabled={!options.length || !product} onClick={() => setModal('run')}>
                  采集参考价
                </Button>
                <Button type="primary" disabled={!rows?.length} onClick={() => setModal('manual')}>
                  手动录入
                </Button>
              </div>
            </div>
            {!options.length && rules.data && (
              <div className="muted prompt">启用区域规则并填写抓取指令后可发起采集。</div>
            )}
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
                        <div className="quiet">{statusText[r.status]}</div>
                        {r.refresh_status && (
                          <div className="quiet">
                            刷新{statusText[r.refresh_status as OwnerReference['status']]}
                          </div>
                        )}
                        {r.failure && <div className="danger">{reason(r.failure.reason)}</div>}
                      </>
                    ),
                  },
                  {
                    title: '参考价（USD）',
                    num: true,
                    render: (r) => (
                      <>
                        <div>{money(r.reference_usd)}</div>
                        {r.original_currency && !['USD', 'CNY'].includes(r.original_currency) && (
                          <small>
                            {r.original_currency} {money(r.original_amount)}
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
                        {money(r.reference_cny)}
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
                        <div className="quiet">报价　{r.source_quoted_at ?? '暂无'}</div>
                        <div className="quiet">采集　{beijing(r.collected_at)}</div>
                      </>
                    ),
                  },
                  {
                    title: '操作',
                    actions: true,
                    render: (r) => <LinkButton onClick={() => setHistory(r)}>采集历史</LinkButton>,
                  },
                ]}
              />
            )}
          </>
        )}
        {tab === 'rules' && (
          <>
            <div className="toolbar">
              <h2>区域抓取规则</h2>
              <Button type="primary" disabled={!rules.data} onClick={() => setModal('rules')}>
                编辑规则
              </Button>
            </div>
            <Feedback result={rules} />
            {rules.data && (
              <Records
                rows={rules.data.items}
                id={(r) => r.region}
                columns={[
                  { title: '区域', render: (r) => <b>{r.label}</b> },
                  { title: '状态', render: (r) => <Status active={r.enabled} /> },
                  {
                    title: '抓取指令',
                    render: (r) => <div className="pre">{r.instruction || '未配置'}</div>,
                    width: '38%',
                  },
                  { title: '采集间隔', render: (r) => r.interval_minutes + ' 分钟' },
                  { title: '有效期', render: (r) => r.valid_hours + ' 小时' },
                  { title: '版本', render: (r) => 'v' + r.version },
                ]}
              />
            )}
          </>
        )}
        {tab === 'tasks' && (
          <Tasks
            runs={runs}
            targets={regions}
            skus={Object.fromEntries(items.map((p) => [p.sku, p.name]))}
          />
        )}
      </section>
      {modal === 'manual' && product && rows?.length && (
        <ReferenceForm name={product.name} rows={rows} close={close} done={refs.reload} />
      )}
      {modal === 'rules' && rules.data && (
        <RuleForm rows={rules.data.items} close={close} done={reload} />
      )}
      {modal === 'run' && product && (
        <StartRun product={product} runs={runs} options={options} close={close} reload={reload} />
      )}
      {history && (
        <History
          sku={history.sku}
          region={history.region as Region}
          name={product?.name}
          close={() => setHistory(undefined)}
        />
      )}
    </>
  )
}
