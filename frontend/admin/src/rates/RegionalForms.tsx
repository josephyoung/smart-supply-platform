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
      <p className="help">人工锁定与持续清空都会阻止采用自动价。恢复自动后，仅展示有效的采集结果。</p>
      {original.map((r, i) => (
        <div className="regionEdit" key={r.region}>
          <h3>{r.label}</h3>
          {latest !== original && (
            <Alert
              type="warning"
              title={`当前 v${latest[i].version} · ${modeText[latest[i].mode]} · ${money(latest[i].reference_usd, '$')}`}
            />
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
      ))}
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
        规则按区域共享。指令留空表示未配置。启用且配置完整后，定时采集会覆盖所有启用型号。
      </p>
      {original.map((r, i) => (
        <section key={r.region} className="regionEdit">
          <div className="spread">
            <h3>{r.label}</h3>
            <Form.Item name={[r.region, 'enabled']} valuePropName="checked" noStyle>
              <Switch aria-label={r.label + '启用'} checkedChildren="启用" unCheckedChildren="停用" />
            </Form.Item>
          </div>
          {latest !== original && (
            <Alert
              type="warning"
              title={`当前 v${latest[i].version} · ${latest[i].enabled ? '启用' : '停用'} · 每 ${latest[i].interval_minutes} 分钟 · 有效 ${latest[i].valid_hours} 小时`}
              description={latest[i].instruction || '未配置'}
            />
          )}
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
      ))}
    </Dialog>
  )
}
