import { useState } from 'react'
import { Alert, App, Form, Input, InputNumber, Select, Switch } from 'antd'
import { money } from '../../../shared/format'
import { consoleApi as api } from '../api'
import { amountRule, Dialog, required, requiredValue } from '../ui'
import {
  modeText,
  referenceChanges,
  ruleChanges,
  type OwnerReference,
  type PriceDraft,
  type Rule,
  type RuleDraft,
} from './pricing'

type Actions = { close: () => void; done: () => void }
export function ReferenceForm({
  name,
  rows,
  done,
  close,
}: Actions & { name: string; rows: OwnerReference[] }) {
  const [original] = useState(rows)
  const [latest, set] = useState(rows)
  const [form] = Form.useForm<PriceDraft>()
  const { message } = App.useApp()
  const params = { sku: original[0].sku }
  return (
    <Dialog<PriceDraft>
      title={'手动录入 · ' + name}
      close={close}
      form={form}
      initial={Object.fromEntries(
        original.map((row) => [row.region, { mode: row.mode, value: row.reference_usd }]),
      )}
      submit={async (v) => {
        const changes = referenceChanges(original, latest, v)
        if (!Object.keys(changes).length) throw new Error('尚未修改参考价')
        await api('patch', '/admin/products/{sku}/references', { params, body: { changes } })
        message.success('已更新 ' + Object.keys(changes).length + ' 个区域')
        done()
      }}
      recover={async (e) => {
        if (e.code === 'stale_version') {
          set(await api('get', '/admin/products/{sku}/references', { params }))
          done()
        }
        if (e.status === 404) done()
      }}
    >
      <p className="help">
        人工锁定与持续清空都会阻止采用自动价。恢复自动后，沿用上次成功报价并标明时效。
      </p>
      {original.map((r) => {
        const current = latest.find((v) => v.region === r.region)
        return (
          <div className="regionEdit" key={r.region}>
            <h3>{r.label}</h3>
            {!current ? (
              <Alert type="warning" title="区域已失效，请重新打开" />
            ) : (
              latest !== original && (
                <Alert
                  type="warning"
                  title={`当前 v${current.version} · ${modeText[current.mode]} · ${money(current.reference_usd, '$')}`}
                />
              )
            )}
            <div className="formGrid">
              <Form.Item name={[r.region, 'mode']} label="采用方式">
                <Select
                  aria-label={r.label + '采用方式'}
                  options={Object.entries(modeText).map(([value, label]) => ({ value, label }))}
                />
              </Form.Item>
              <Form.Item noStyle shouldUpdate>
                {() => {
                  const mode = form.getFieldValue([r.region, 'mode'])
                  return (
                    <Form.Item
                      name={[r.region, 'value']}
                      label="参考价（USD）"
                      rules={mode === 'manual' ? [required, amountRule] : []}
                    >
                      <Input
                        aria-label={r.label + '参考价'}
                        inputMode="decimal"
                        disabled={mode === 'clear' || undefined}
                        placeholder={mode === 'auto' ? '输入金额即锁定人工价' : '请输入美元金额'}
                        onChange={() => {
                          if (mode === 'auto') form.setFieldValue([r.region, 'mode'], 'manual')
                        }}
                      />
                    </Form.Item>
                  )
                }}
              </Form.Item>
            </div>
          </div>
        )
      })}
    </Dialog>
  )
}

export function RuleForm({ rows, done, close }: Actions & { rows: Rule[] }) {
  const [original] = useState(rows)
  const [latest, set] = useState(rows)
  const { message } = App.useApp()
  return (
    <Dialog<RuleDraft>
      title="编辑区域抓取规则"
      close={close}
      width={780}
      initial={Object.fromEntries(original.map((row) => [row.region, row]))}
      submit={async (v) => {
        const changes = ruleChanges(original, latest, v)
        if (!Object.keys(changes).length) throw new Error('尚未修改抓取规则')
        await api('patch', '/admin/market-rules', { body: { changes } })
        message.success('区域规则已保存')
        done()
      }}
      recover={async (e) => {
        if (e.code === 'stale_version') {
          set((await api('get', '/admin/market-rules', {})).items)
          done()
        }
      }}
    >
      <p className="help">
        区域改名会隔离旧自动报价，修改指令保留正式价。指令留空表示未配置。启用且配置完整后，定时采集会覆盖所有启用型号。
      </p>
      {original.map((r) => {
        const current = latest.find((v) => v.region === r.region)
        return (
          <section key={r.region} className="regionEdit">
            <div className="spread">
              <h3>{r.label}</h3>
              <Form.Item name={[r.region, 'enabled']} valuePropName="checked" noStyle>
                <Switch aria-label={r.label + '启用'} checkedChildren="启用" unCheckedChildren="停用" />
              </Form.Item>
            </div>
            {!current ? (
              <Alert type="warning" title="区域已失效，请重新打开" />
            ) : (
              latest !== original && (
                <Alert
                  type="warning"
                  title={`当前 v${current.version} · ${current.enabled ? '启用' : '停用'} · 每 ${current.interval_minutes} 分钟 · 有效 ${current.valid_hours} 小时`}
                  description={
                    current.label +
                    ' · 排序 ' +
                    current.sort +
                    ' · ' +
                    (current.instruction || '未配置')
                  }
                />
              )
            )}
            <div className="formGrid">
              <Form.Item name={[r.region, 'label']} label="区域名" rules={[required]}>
                <Input aria-label={r.label + '区域名'} />
              </Form.Item>
              <Form.Item
                name={[r.region, 'sort']}
                label="排序"
                rules={[requiredValue, { type: 'integer' }]}
              >
                <InputNumber aria-label={r.label + '排序'} />
              </Form.Item>
            </div>
            <Form.Item name={[r.region, 'instruction']} label="抓取指令">
              <Input.TextArea aria-label={r.label + '抓取指令'} maxLength={4000} rows={2} />
            </Form.Item>
            <div className="formGrid">
              <Form.Item
                name={[r.region, 'interval_minutes']}
                label="采集间隔（分钟）"
                rules={[
                  requiredValue,
                  { type: 'integer', min: 1, max: 43200, message: '请输入 1 到 43200 的整数' },
                ]}
              >
                <InputNumber />
              </Form.Item>
              <Form.Item
                name={[r.region, 'valid_hours']}
                label="有效期（小时）"
                rules={[
                  requiredValue,
                  { type: 'integer', min: 1, max: 8760, message: '请输入 1 到 8760 的整数' },
                ]}
              >
                <InputNumber />
              </Form.Item>
            </div>
          </section>
        )
      })}
    </Dialog>
  )
}

export function NewRegion({ close, done }: Actions) {
  return (
    <Dialog<import('../api').Models['NewRegion']>
      title="新增区域"
      close={close}
      initial={{ enabled: false, sort: 0, interval_minutes: 360, valid_hours: 48, instruction: '' }}
      submit={async (v) => {
        await api('post', '/admin/market-rules', {
          body: { ...v, label: v.label.trim(), instruction: v.instruction?.trim() },
        })
        done()
      }}
      recover={done}
    >
      <div className="formGrid">
        <Form.Item
          name="region"
          label="区域 ID"
          rules={[
            required,
            {
              pattern: /^[a-zA-Z0-9][a-zA-Z0-9_-]*$/,
              message: '以字母或数字开头，仅限字母、数字、下划线和连字符',
            },
          ]}
        >
          <Input />
        </Form.Item>
        <Form.Item name="label" label="区域名" rules={[required]}>
          <Input />
        </Form.Item>
        <Form.Item name="sort" label="排序" rules={[requiredValue, { type: 'integer' }]}>
          <InputNumber />
        </Form.Item>
        <Form.Item name="enabled" label="启用区域" valuePropName="checked">
          <Switch />
        </Form.Item>
        <Form.Item
          name="interval_minutes"
          label="采集间隔（分钟）"
          rules={[requiredValue, { type: 'integer', min: 1, max: 43200 }]}
        >
          <InputNumber />
        </Form.Item>
        <Form.Item
          name="valid_hours"
          label="有效期（小时）"
          rules={[requiredValue, { type: 'integer', min: 1, max: 8760 }]}
        >
          <InputNumber />
        </Form.Item>
      </div>
      <Form.Item name="instruction" label="抓取指令">
        <Input.TextArea maxLength={4000} />
      </Form.Item>
    </Dialog>
  )
}
export function Archive({ row, close, done }: Actions & { row: Rule }) {
  const action = row.archived ? '恢复' : '归档'
  const expected_version = row.version
  return (
    <Dialog
      title={action + '区域'}
      close={close}
      ok={'确认' + action}
      danger={!row.archived}
      submit={async () => {
        if (row.archived)
          await api('patch', '/admin/market-rules', {
            body: { changes: { [row.region]: { expected_version, archived: false } } },
          })
        else
          await api('delete', '/admin/market-rules/{region}', {
            params: { region: row.region },
            query: { expected_version },
          })
        done()
      }}
      recover={() => {
        done()
        close()
      }}
    >
      <p>
        {action}「{row.label}」？
        {row.archived ? '恢复后请单独设置启用状态。' : '将停止相关任务并隔离旧自动报价，保留采集历史。'}
      </p>
    </Dialog>
  )
}
