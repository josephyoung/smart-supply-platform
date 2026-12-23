import { useState, type ReactNode } from 'react'
import { Button, Form, Input, InputNumber, Switch, Alert } from 'antd'
import { consoleApi as api, type Models } from '../api'
import { useResource } from '../../../shared/resource'
import { beijing, today } from '../../../shared/format'
import { Dialog, Feedback, required, requiredValue } from '../ui'
import type { Kind } from './useRuns'

type Close = { close: () => void }
type Refresh = { reload: () => void }
function Config<T extends { version: number }>({
  initial,
  title,
  save,
  read,
  children,
  close,
  reload,
}: Close &
  Refresh & {
    initial: T
    title: string
    save: (draft: T, version: number) => Promise<unknown>
    read: () => Promise<T>
    children: ReactNode
  }) {
  const [base, set] = useState(initial)
  return (
    <Dialog<T>
      title={title}
      initial={initial}
      close={close}
      submit={async (v) => {
        await save(v, base.version)
        reload()
      }}
      recover={async (e) => {
        if (e.status === 409) set(await read())
      }}
    >
      {base !== initial && (
        <Alert
          type="warning"
          title="配置已变化，请核对服务器当前值后重新保存"
          description={<pre className="pre">{JSON.stringify(base, null, 2)}</pre>}
        />
      )}
      {children}
    </Dialog>
  )
}
function delta<T extends object>(original: T, draft: T) {
  const changes: Partial<T> = {}
  for (const k of Object.keys(draft) as (keyof T)[]) if (original[k] !== draft[k]) changes[k] = draft[k]
  if (!Object.keys(changes).length) throw new Error('尚未修改配置')
  return changes
}
export function Schedule({ close, reload }: Close & Refresh) {
  const data = useResource('schedule', (scope) => api('get', '/admin/fx-schedule', { scope }))
  if (!data.data)
    return (
      <Dialog title="汇率定时配置" close={close}>
        <Feedback result={data} />
      </Dialog>
    )
  const initial = { ...data.data, at_local: data.data.at_local.slice(0, 5) }
  return (
    <Config
      title="汇率定时配置"
      initial={initial}
      close={close}
      reload={reload}
      read={() => api('get', '/admin/fx-schedule', {})}
      save={(v, expected_version) =>
        api('patch', '/admin/fx-schedule', { body: { expected_version, ...delta(initial, v) } })
      }
    >
      <p className="help">定时采集还需开启全局定时扫描。下次到期（北京） {beijing(initial.due)}</p>
      <Form.Item name="enabled" label="汇率定时采集" valuePropName="checked">
        <Switch />
      </Form.Item>
      <Form.Item name="at_local" label="北京时间" rules={[required]}>
        <Input type="time" />
      </Form.Item>
      <div className="formGrid">
        <Form.Item
          name="retry_minutes"
          label="重试间隔（分钟）"
          rules={[requiredValue, { type: 'integer', min: 1, max: 240 }]}
        >
          <InputNumber min={1} max={240} />
        </Form.Item>
        <Form.Item
          name="max_retries"
          label="重试次数"
          rules={[requiredValue, { type: 'integer', min: 0 }]}
        >
          <InputNumber min={0} />
        </Form.Item>
      </div>
    </Config>
  )
}
const names = { fx: '汇率', market: '市场', news: '资讯' }
function Prompt({ kind, close, reload }: { kind: Kind } & Close & Refresh) {
  const params = { kind }
  const data = useResource(kind, (scope) =>
    api('get', '/admin/agent-prompts/{kind}', { params, scope }),
  )
  if (!data.data)
    return (
      <Dialog title="模块指令" close={close}>
        <Feedback result={data} />
      </Dialog>
    )
  return (
    <Config
      title={names[kind] + '模块指令'}
      initial={data.data}
      close={close}
      reload={reload}
      read={() => api('get', '/admin/agent-prompts/{kind}', { params })}
      save={(v, expected_version) =>
        api('patch', '/admin/agent-prompts/{kind}', {
          params,
          body: { expected_version, instruction: v.instruction.trim() },
        })
      }
    >
      <p className="help">保存变更会取消本模块正在执行及排队的旧任务。</p>
      <Form.Item name="instruction" label="模块指令" rules={[required]}>
        <Input.TextArea rows={12} />
      </Form.Item>
    </Config>
  )
}
export function usageText(usage: Models['AgentUsage']['usage']) {
  return usage == null
    ? '暂无计量'
    : Object.entries(usage)
        .map(([k, v]) => k + ' ' + v)
        .join(' · ')
}
const modes = { scheduled: '定时扫描', queue_only: '仅消费队列', offline: '无近期心跳' }
export function Controls({ reload }: Refresh) {
  const [open, setOpen] = useState(false)
  const [settings, edit] = useState<Models['CollectionSettings']>()
  const [kind, prompt] = useState<Kind>()
  const [day, choose] = useState(today)
  const key = open ? 'monitor' : null
  const config = useResource(key, (scope) => api('get', '/admin/collection-settings', { scope }))
  const health = useResource(key, (scope) => api('get', '/admin/collection-health', { scope }))
  const usage = useResource(open ? day || null : null, (scope) =>
    api('get', '/admin/agent-usage', { scope, query: { day } }),
  )
  const prompts = useResource(key, (scope) => api('get', '/admin/agent-prompts', { scope }))
  const h = health.data,
    u = usage.data,
    s = config.data
  function refresh() {
    config.reload()
    health.reload()
    usage.reload()
    prompts.reload()
    reload()
  }
  return (
    <>
      <Button onClick={() => setOpen(true)}>采集设置与运行状态</Button>
      {open && (
        <Dialog title="采集设置与运行状态" width={800} close={() => setOpen(false)}>
          <div className="stack">
            <div className="spread">
              <h3>全局采集</h3>
              <Button onClick={refresh}>刷新状态</Button>
            </div>
            <Feedback result={config} />
            {s && (
              <div className="spread">
                定时扫描{s.scheduler_enabled ? '已开启' : '已关闭'} · 每批 Token 预算{' '}
                {s.token_budget ?? '沿用部署配置'}
                <Button onClick={() => edit(s)}>编辑设置</Button>
              </div>
            )}
            <Feedback result={health} />
            {h && (
              <div className="record">
                <b>{modes[h.mode]}</b> · 排队 {h.queued} · 执行中 {h.running}
                <p>
                  到期区域 {h.overdue_regions.join('、') || '无'} · 到期来源 {h.overdue_sources} · 汇率
                  {h.fx_due ? '已到期' : '未到期'}
                </p>
                <p>采集间隔超过有效期的区域 {h.interval_exceeds_validity.join('、') || '无'}</p>
              </div>
            )}
            <Feedback result={prompts} />
            <div className="tools">
              {prompts.data?.items.map((r) => (
                <Button key={r.kind} onClick={() => prompt(r.kind)}>
                  {names[r.kind]}指令 v{r.version}
                </Button>
              ))}
            </div>
            <div className="spread">
              <h3>每日用量（北京）</h3>
              <Input
                type="date"
                aria-label="用量日期"
                style={{ width: 180 }}
                value={day}
                onChange={(e) => choose(e.target.value)}
              />
            </div>
            <Feedback result={usage} />
            {u && (
              <div className="record">
                已计量 {u.metered_groups} 批 · 达到预算 {u.budget_reached_groups} 批
                <p>合计 {usageText(u.usage)}</p>
                {Object.entries(u.by_skill).map(([skill, v]) => (
                  <p key={skill}>
                    {skill}　{usageText(v)}
                  </p>
                ))}
                <p className="quiet">
                  未计量任务 {u.task_records_without_meter} · 未上报调用 {u.unreported_calls}
                </p>
              </div>
            )}
          </div>
        </Dialog>
      )}
      {kind && <Prompt kind={kind} close={() => prompt(undefined)} reload={refresh} />}
      {settings && (
        <Config
          title="编辑采集设置"
          initial={settings}
          close={() => edit(undefined)}
          reload={refresh}
          read={() => api('get', '/admin/collection-settings', {})}
          save={(v, expected_version) =>
            api('patch', '/admin/collection-settings', {
              body: { expected_version, ...delta(settings, v) },
            })
          }
        >
          <Form.Item name="scheduler_enabled" label="全局定时扫描" valuePropName="checked">
            <Switch />
          </Form.Item>
          <p className="help">关闭后保留已提交任务、人工采集和必要汇率查询。</p>
          <Form.Item
            name="token_budget"
            label="每批 Token 预算（清空恢复部署配置）"
            rules={[{ type: 'integer', min: 1, max: Number.MAX_SAFE_INTEGER }]}
          >
            <InputNumber min={1} />
          </Form.Item>
        </Config>
      )}
    </>
  )
}
