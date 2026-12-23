import { useState } from 'react'
import { Form, Input, InputNumber, Alert, Button } from 'antd'
import { Dialog, required, requiredValue } from '../ui'
import { kinds, frequency, savePlan, warning, type Plan, type Timing, type Filter } from './plans'
export function KindFilter({
  value,
  onChange,
  plans,
}: {
  value: Filter
  onChange: (v: Filter) => void
  plans?: Plan[]
}) {
  return (
    <div className="tools kindFilter" role="group" aria-label="按采集类型筛选">
      {(['all', 'fx', 'market', 'news'] as const).map((k) => (
        <Button
          key={k}
          aria-pressed={value === k}
          type={value === k ? 'primary' : 'default'}
          onClick={() => onChange(k)}
        >
          {k === 'all' ? '全部' : kinds[k]}
          {plans ? ' ' + plans.filter((p) => k === 'all' || p.kind === k).length : ''}
        </Button>
      ))}
    </div>
  )
}
export function Schedule({
  plan,
  current,
  close,
  reload,
}: {
  plan: Plan
  current?: Plan
  close: () => void
  reload: () => void
}) {
  const [form] = Form.useForm<Timing>()
  const interval = Form.useWatch('interval_minutes', form)
  const [conflict, setConflict] = useState(false)
  const fx = plan.kind === 'fx'
  return (
    <Dialog<Timing>
      form={form}
      title={'编辑计划 · ' + plan.name}
      close={close}
      initial={
        plan.kind === 'fx'
          ? { ...plan.data, at_local: plan.data.at_local.slice(0, 5) }
          : { interval_minutes: plan.data.interval_minutes }
      }
      disabled={!current || (conflict && current.data.version === plan.data.version)}
      ok="保存计划"
      submit={async (v) => {
        if (!current) return false
        await savePlan(plan, v, conflict ? current.data.version : plan.data.version)
        reload()
      }}
      recover={(e) => {
        if (e.status === 409) setConflict(true)
        reload()
      }}
    >
      {!current ? (
        <Alert type="warning" title="计划已失效，请关闭并刷新" />
      ) : (
        conflict && (
          <Alert
            type="warning"
            title={
              '请核对最新计划 v' +
              current.data.version +
              ' · ' +
              frequency(current) +
              (current.kind === 'fx'
                ? ' · 重试间隔 ' +
                  current.data.retry_minutes +
                  ' 分钟，最多 ' +
                  current.data.max_retries +
                  ' 次'
                : '')
            }
          />
        )
      )}
      {fx ? (
        <>
          <Form.Item name="at_local" label="每日时间（北京）" rules={[required]}>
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
              label="最多重试次数"
              rules={[requiredValue, { type: 'integer', min: 0 }]}
            >
              <InputNumber min={0} />
            </Form.Item>
          </div>
        </>
      ) : (
        <>
          <p>
            {plan.kind === 'market'
              ? '报价有效期 ' + plan.data.valid_hours + ' 小时 · 覆盖全部启用型号'
              : '首次回溯 ' + plan.data.backfill_days + ' 天'}
          </p>
          <Form.Item
            name="interval_minutes"
            label="采集间隔（分钟）"
            rules={[requiredValue, { type: 'integer', min: 1, max: 43200 }]}
          >
            <InputNumber min={1} max={43200} />
          </Form.Item>
          {plan.kind === 'market' && interval != null && interval > plan.data.valid_hours * 60 && (
            <p className="danger">间隔超过有效期，报价可能在下次采集前过期。</p>
          )}
        </>
      )}
      <Alert
        type="warning"
        showIcon
        title={fx ? '修改汇率计划可能取消该计划未完成的任务。' : warning}
      />
    </Dialog>
  )
}
