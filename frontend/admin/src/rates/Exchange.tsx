import { useState } from 'react'
import { Alert, App, Button, Form, Input } from 'antd'
import { beijing } from '../../../shared/format'
import { useResource } from '../../../shared/resource'
import { consoleApi as api, type Models } from '../api'
import { useRefresh } from '../hooks'
import { Dialog, Feedback, Records, required } from '../ui'

export function Exchange({ day, updated }: { day: string; updated: () => void }) {
  const fx = useResource(day, (scope) => api('get', '/admin/fx/{day}', { params: { day }, scope }))
  const [modal, setModal] = useState<'edit' | 'cross' | 'history'>()
  useRefresh(fx.reload)
  const close = () => setModal(undefined)
  const { data } = fx
  function done() {
    fx.reload()
    updated()
  }
  return (
    <section className="surface spread pad">
      <Feedback result={fx} />
      {data && (
        <>
          <div>
            <h2>今日汇率</h2>
            <div className="activeRate">
              {data.rate === null ? '暂无汇率' : '1 USD = ' + data.rate + ' CNY'}
            </div>
            <p className="quiet">
              {day}（北京时间）{data.version > 0 ? ' · v' + data.version : ''}
            </p>
          </div>
          <div className="tools">
            <Button type="link" onClick={() => setModal('history')}>
              版本历史
            </Button>
            <Button onClick={() => setModal('cross')}>录入交叉汇率</Button>
            <Button onClick={() => setModal('edit')}>编辑</Button>
          </div>
          {modal === 'edit' && <FxForm initial={data} close={close} done={done} />}
          {modal === 'cross' && <Cross day={day} close={close} done={done} />}
          {modal === 'history' && <FxHistory day={day} close={close} />}
        </>
      )}
    </section>
  )
}
type Actions = { close: () => void; done: () => void }
function FxForm({ initial, close, done }: Actions & { initial: Models['FX'] }) {
  const [fx, set] = useState(initial)
  const { message } = App.useApp()
  const params = { day: fx.day }
  return (
    <Dialog<{ rate: string }>
      title="编辑今日汇率"
      close={close}
      initial={{ rate: fx.rate ?? '' }}
      submit={async (v) => {
        await api('put', '/admin/fx/{day}', {
          params,
          body: { rate: v.rate, expected_version: fx.version },
        })
        message.success('已采用新汇率')
        done()
      }}
      recover={async (e) => {
        if (e.code === 'stale_version') {
          set(await api('get', '/admin/fx/{day}', { params }))
          done()
        }
      }}
    >
      <p className="help">{fx.day}　保存后重新换算参考价，不触发采集。</p>
      {fx !== initial && <Alert type="warning" title={'当前汇率 ' + fx.rate + ' · v' + fx.version} />}
      <Form.Item
        name="rate"
        label="1 USD 兑换人民币（CNY）"
        rules={[
          required,
          { pattern: /^(?!0+(?:\.0+)?$)\d{1,12}(?:\.\d{1,4})?$/, message: '请输入正数，最多四位小数' },
        ]}
      >
        <Input inputMode="decimal" autoFocus />
      </Form.Item>
    </Dialog>
  )
}

function FxHistory({ day, close }: { day: string; close: () => void }) {
  const [date, setDate] = useState(day)
  const history = useResource(date || null, (scope) =>
    api('get', '/admin/fx/{day}/history', { params: { day: date }, scope }),
  )
  return (
    <Dialog title="汇率版本历史" close={close}>
      <div className="stack">
        <Input
          aria-label="历史日期"
          type="date"
          value={date}
          onChange={(e) => setDate(e.target.value)}
        />
        <Feedback result={history} />
        {history.data && (
          <Records
            rows={history.data}
            id={(r) => r.version}
            empty="当天没有已采用汇率"
            columns={[
              { title: '版本', render: (r) => <b>v{r.version}</b> },
              { title: '采用时间（北京）', render: (r) => beijing(r.adopted) },
              { title: '1 USD 兑换 CNY', num: true, render: (r) => r.rate },
            ]}
          />
        )}
      </div>
    </Dialog>
  )
}

type CrossFields = { day: string; currency: string; usd_per_unit: string; source: string }
function Cross({ day, close, done }: Actions & { day: string }) {
  const [review, setReview] = useState<CrossFields>()
  const { message } = App.useApp()
  return (
    <Dialog<CrossFields>
      title="录入交叉汇率"
      close={close}
      initial={{ day }}
      ok={review ? '确认覆盖' : '核对汇率'}
      onChange={() => setReview(undefined)}
      submit={async (v) => {
        if (!review) {
          setReview(v)
          return false
        }
        await api('put', '/admin/fx/{day}/cross/{currency}', {
          params: { day: review.day, currency: review.currency },
          body: { source: review.source, usd_per_unit: review.usd_per_unit },
        })
        message.success('交叉汇率已更新')
        done()
      }}
    >
      <p className="help">仅可录入当日汇率。同币种再次录入会覆盖原值。</p>
      <div className="formGrid">
        <Form.Item label="业务日" name="day" rules={[required]}>
          <Input type="date" min={day} max={day} />
        </Form.Item>
        <Form.Item
          label="原币币种"
          name="currency"
          normalize={(v) => v.toUpperCase()}
          rules={[
            required,
            { pattern: /^(?!USD|CNY)[A-Z]{3}$/, message: '请输入 USD、CNY 之外的三位币种代码' },
          ]}
        >
          <Input placeholder="例如 EUR" maxLength={3} />
        </Form.Item>
      </div>
      <Form.Item
        label="每单位原币可兑换美元（USD）"
        name="usd_per_unit"
        rules={[
          required,
          { pattern: /^(?!0+(?:\.0+)?$)\d{1,12}(?:\.\d{1,10})?$/, message: '请输入正数，最多十位小数' },
        ]}
      >
        <Input inputMode="decimal" />
      </Form.Item>
      <Form.Item name="source" label="汇率来源" rules={[required]}>
        <Input maxLength={300} />
      </Form.Item>
      {review && (
        <Alert
          type="warning"
          title={`${review.day}　1 ${review.currency} = ${review.usd_per_unit} USD`}
          description={'来源　' + review.source + '。确认后将覆盖该币种当日汇率。'}
        />
      )}
    </Dialog>
  )
}
