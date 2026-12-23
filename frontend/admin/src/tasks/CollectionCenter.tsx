import { useState } from 'react'
import { App, Button, Switch, Tabs } from 'antd'
import { PlayCircleOutlined, ClockCircleOutlined } from '@ant-design/icons'
import { consoleApi as api, type Models } from '../api'
import { explain } from '../errors'
import { useRefresh } from '../hooks'
import { Dialog, Feedback, LinkButton, Records } from '../ui'
import { useResource } from '../../../shared/resource'
import { beijing } from '../../../shared/format'
import { readDirectory } from '../rates/pricing'
import { useRuns } from './useRuns'
import { StartRun, Tasks } from './Tasks'
import { KindFilter, Schedule } from './Controls'
import {
  available,
  keyOf,
  frequency,
  scopeText,
  kinds,
  savePlan,
  warning,
  type Filter,
  type Plan,
} from './plans'

export default function CollectionCenter({ sku }: { sku: string }) {
  const [tab, setTab] = useState('plans')
  const [filter, select] = useState<Filter>('all')
  const [editing, edit] = useState<Plan>()
  const [launch, start] = useState<Plan>()
  const [scope, limit] = useState<Plan>()
  const [batchOnly, batch] = useState(false)
  const [toggle, setToggle] = useState<Models['CollectionSettings']>()
  const [busy, setBusy] = useState('')
  const { message } = App.useApp()
  const settings = useResource('global', (scope) => api('get', '/admin/collection-settings', { scope }))
  const fx = useResource('fx', (scope) => api('get', '/admin/fx-schedule', { scope }))
  const rules = useResource('market', (scope) =>
    api('get', '/admin/market-rules', { scope, query: { include_archived: true } }),
  )
  const sources = useResource('news', (scope) => api('get', '/admin/news-sources', { scope }))
  const directory = useResource('models', (scope) =>
    readDirectory((offset, limit) =>
      api('get', '/admin/products', { scope, query: { offset, limit } }),
    ),
  )
  function refresh() {
    settings.reload()
    fx.reload()
    rules.reload()
    sources.reload()
    directory.reload()
  }
  useRefresh(refresh)
  const runs = useRuns(refresh)
  function reload() {
    refresh()
    runs.reload()
  }
  const plans: Plan[] = []
  if (fx.data && !fx.error) plans.push({ kind: 'fx', id: 'fx', name: '美元兑人民币', data: fx.data })
  for (const data of rules.error ? [] : (rules.data?.items ?? []))
    if (!data.archived) plans.push({ kind: 'market', id: data.region, name: data.label, data })
  for (const data of sources.error ? [] : (sources.data?.items ?? []))
    plans.push({ kind: 'news', id: data.id, name: data.name, data })
  const config = settings.error ? undefined : settings.data
  const enabled = config?.scheduler_enabled
  const locked = !!busy || rules.loading || sources.loading || fx.loading
  async function change(p: Plan) {
    if (locked) return
    setBusy(keyOf(p))
    try {
      await savePlan(p, { enabled: !p.data.enabled })
      message.success(p.name + (p.data.enabled ? '已停用' : '已启用'))
    } catch (e) {
      message.error(explain(e))
    } finally {
      reload()
      setBusy('')
    }
  }
  function records(plan?: Plan, only = false) {
    limit(plan)
    batch(only)
    setTab('runs')
  }
  const models = directory.data?.items ?? []
  const labels = new Map((rules.data?.items ?? []).map((r) => [r.region, r.label]))
  const pause = toggle?.scheduler_enabled
  return (
    <section className="surface centerPage">
      <Tabs
        className="tabBar"
        activeKey={tab}
        onChange={(v) => (v === 'runs' ? records() : setTab(v))}
        items={[
          { key: 'plans', label: '定时计划' },
          { key: 'runs', label: '执行记录' },
        ]}
      />
      {[settings, fx, rules, sources, directory].map((result, i) => (
        <Feedback result={result} key={i} />
      ))}
      {tab === 'plans' ? (
        <>
          {config && (
            <div className="toolbar globalPlan">
              <div>
                <h2>
                  <ClockCircleOutlined /> 全局定时
                  <span className={enabled ? 'status active' : 'status'}>
                    {enabled ? '已开启' : '已暂停'}
                  </span>
                </h2>
                <div className="quiet">
                  {enabled ? '暂停全局定时后，' : '单项设置已保留，'}手动采集和已入队任务仍可继续。
                </div>
              </div>
              <Button onClick={() => setToggle(config)}>
                {enabled ? '暂停全部定时' : '恢复全部定时'}
              </Button>
            </div>
          )}
          <div className="toolbar">
            <KindFilter value={filter} onChange={select} plans={plans} />
            <span className="quiet">北京时间</span>
          </div>
          <div className="planHint quiet">
            汇率开关仅控制定时。区域和来源停用后无法手动采集。{warning}
          </div>
          <Records
            rows={plans.filter((p) => filter === 'all' || p.kind === filter)}
            id={keyOf}
            empty="没有匹配的定时计划"
            columns={[
              {
                title: '采集目标',
                render: (p) => (
                  <>
                    <b>{p.name}</b>
                    <div className="quiet">{kinds[p.kind]}</div>
                    {p.kind === 'market' && !p.data.configured && (
                      <small className="danger">请先在区域管理补齐采集要求</small>
                    )}
                  </>
                ),
              },
              { title: '覆盖范围', render: scopeText },
              {
                title: '采集频率',
                render: (p) => (
                  <>
                    {frequency(p)}
                    {p.kind === 'market' && p.data.interval_minutes > p.data.valid_hours * 60 && (
                      <div className="danger">间隔超过有效期</div>
                    )}
                  </>
                ),
              },
              {
                title: '下次到期（北京）',
                render: (p) =>
                  !p.data.enabled
                    ? '—'
                    : !config
                      ? '暂无'
                      : enabled
                        ? beijing(p.data.due)
                        : '全局已暂停',
              },
              {
                title: '启用状态',
                render: (p) => (
                  <div className="tools planActions">
                    <Switch
                      aria-label={p.name + '采集'}
                      checked={p.data.enabled}
                      checkedChildren="已启用"
                      unCheckedChildren="已停用"
                      loading={busy === keyOf(p)}
                      disabled={locked}
                      onChange={() => change(p)}
                    />
                    <Button
                      icon={<PlayCircleOutlined />}
                      aria-label={'立即采集 · ' + p.name}
                      disabled={
                        locked ||
                        !available(p) ||
                        (p.kind === 'market' && (directory.loading || !!directory.error))
                      }
                      onClick={() => start(p)}
                    >
                      立即采集
                    </Button>
                  </div>
                ),
              },
              {
                title: '操作',
                actions: true,
                render: (p) => (
                  <div className="actions">
                    <LinkButton disabled={locked} onClick={() => edit(p)}>
                      编辑计划
                    </LinkButton>
                    <LinkButton onClick={() => records(p)}>记录</LinkButton>
                  </div>
                ),
              },
            ]}
          />
        </>
      ) : (
        <Tasks
          runs={runs}
          plans={plans}
          scope={scope}
          resetScope={() => limit(undefined)}
          initialBatch={batchOnly}
          labels={labels}
          skus={new Map(models.map((p) => [p.sku, p.name]))}
          reload={reload}
        />
      )}
      {toggle && (
        <Dialog
          title={pause ? '暂停全部定时' : '恢复全部定时'}
          ok={pause ? '确认暂停' : '确认恢复'}
          close={() => setToggle(undefined)}
          submit={async () => {
            await api('patch', '/admin/collection-settings', {
              body: { expected_version: toggle.version, scheduler_enabled: !pause },
            })
            settings.reload()
          }}
          recover={() => {
            settings.reload()
            setToggle(undefined)
            message.warning('请核对最新全局状态后重试')
          }}
        >
          <p>保留汇率、区域和资讯来源的单项设置，手动采集和已入队任务仍可继续。</p>
          <p>
            {pause ? '暂停后不再自动扫描到期目标。' : '恢复后已到期的启用目标可能在下一轮扫描执行。'}
          </p>
        </Dialog>
      )}
      {editing && (
        <Schedule
          plan={editing}
          current={plans.find((p) => keyOf(p) === keyOf(editing))}
          close={() => edit(undefined)}
          reload={reload}
        />
      )}
      {launch && (
        <StartRun
          plan={launch}
          plans={plans}
          models={directory.error || directory.loading ? [] : models}
          sku={sku}
          runs={runs}
          close={() => start(undefined)}
          submitted={() => records(undefined, true)}
          reload={reload}
        />
      )}
    </section>
  )
}
