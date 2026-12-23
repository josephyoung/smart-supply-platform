import { Schedule } from '../tasks/Controls'
import { StartRun } from '../tasks/Tasks'
import type { Runs } from '../tasks/useRuns'
import { useState, useEffect } from 'react'
import { Alert, App, Button, Form, Input, Segmented, DatePicker } from 'antd'
import dayjs from 'dayjs'
import { beijing } from '../../../shared/format'
import { useResource } from '../../../shared/resource'
import { consoleApi as api, type Models } from '../api'
import { useRefresh } from '../hooks'
import { Dialog, Feedback, Records, required } from '../ui'

export function Exchange({
  day,
  updated,
  runs,
  rev,
}: {
  runs: Runs
  rev: number
  day: string
  updated: () => void
}) {
  const fx = useResource(day, (scope) => api('get', '/admin/fx/{day}', { params: { day }, scope }))
  const [modal, setModal] = useState<'schedule' | 'run' | 'edit' | 'history'>()
  useRefresh(fx.reload)
  useEffect(() => {
    if (rev) fx.reload()
  }, [rev, fx.reload])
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
            <div className="quiet">
              {data.origin === 'manual' ? '人工锁定' : data.origin === 'auto' ? '自动采集' : ''}{' '}
              {data.source_day}{' '}
              {data.source_url && /^https?:\/\//.test(data.source_url) && (
                <a href={data.source_url} target="_blank" rel="noreferrer">
                  汇率来源
                </a>
              )}
              {data.published_at && ' · 发布 ' + beijing(data.published_at)}{' '}
              {data.adopted && ' · 采用 ' + beijing(data.adopted)}
            </div>
          </div>
          <div className="tools">
            <Button onClick={() => setModal('schedule')}>定时配置</Button>
            <Button onClick={() => setModal('run')}>采集汇率</Button>
            <Button type="link" onClick={() => setModal('history')}>
              汇率记录
            </Button>
            <Button onClick={() => setModal('edit')}>编辑</Button>
          </div>
          {modal === 'schedule' && <Schedule close={close} reload={runs.reload} />}
          {modal === 'run' && (
            <StartRun
              kind="fx"
              close={close}
              runs={runs}
              options={[{ value: 'USD', label: '美元兑人民币' }]}
              reload={done}
            />
          )}
          {modal === 'edit' && <FxForm initial={data} close={close} done={done} />}
          {modal === 'history' && <FxHistory rev={rev} day={day} close={close} />}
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

type Period = 'day' | 'month' | 'year'

function FxHistory({ day, close, rev }: { rev: number; day: string; close: () => void }) {
  const [period, setPeriod] = useState<Period>('day')
  const [date, setDate] = useState(day)
  const history = useResource(period + date + rev, (scope) =>
    api('get', '/admin/fx/{day}/history', { params: { day: date }, query: { period }, scope }),
  )
  return (
    <Dialog title="汇率记录" close={close} width={680}>
      <div className="stack">
        <div className="tools">
          <Segmented<Period>
            value={period}
            onChange={setPeriod}
            options={[
              { label: '按日', value: 'day' },
              { label: '按月', value: 'month' },
              { label: '按年', value: 'year' },
            ]}
          />
          <DatePicker
            aria-label="历史日期"
            picker={period === 'day' ? 'date' : period}
            allowClear={false}
            value={dayjs(date)}
            onChange={(value) => value && setDate(value.format('YYYY-MM-DD'))}
          />
        </div>
        <span className="quiet">
          1 USD 兑换 CNY ·{' '}
          {period === 'day'
            ? '当日全部记录'
            : period === 'month'
              ? date.slice(0, 7) + ' 每日最后一笔'
              : date.slice(0, 4) + ' 年每月最后一笔'}
          （北京时间）
        </span>
        <Feedback result={history} />
        {history.data && (
          <>
            {history.data.length > 0 && <RateChart rows={history.data} period={period} />}
            <Records
              rows={history.data}
              id={(r) => r.day + '-' + r.version}
              empty="所选时段暂无汇率记录"
              columns={[
                { title: '版本', render: (r) => <b>v{r.version}</b> },
                { title: '采用时间（北京）', render: (r) => beijing(r.adopted) },
                { title: '1 USD 兑换 CNY', num: true, render: (r) => r.rate },
              ]}
            />
          </>
        )}
      </div>
    </Dialog>
  )
}

function RateChart({ rows, period }: { rows: Models['FX'][]; period: Period }) {
  const values = rows.map((r) => Number(r.rate))
  const min = Math.min(...values),
    max = Math.max(...values)
  const mid = (min + max) / 2,
    span = Math.max(max - min, 0.0002)
  const points = [...rows].reverse().map((r, i) => ({
    x: rows.length === 1 ? 325 : 76 + (500 * i) / (rows.length - 1),
    y: 90 - ((Number(r.rate) - mid) * 128) / span,
    label:
      period === 'day'
        ? beijing(r.adopted).slice(11) + ' v' + r.version
        : period === 'month'
          ? r.day.slice(5)
          : r.day.slice(5, 7) + '月',
    row: r,
  }))
  return (
    <svg viewBox="0 0 610 200" width="100%" role="img" aria-label="美元兑人民币汇率曲线">
      {[-1, 0, 1].map((n) => (
        <g key={n}>
          <line x1="76" x2="575" y1={90 - 64 * n} y2={90 - 64 * n} stroke="#e2e8f0" />
          <text x="66" y={95 - 64 * n} textAnchor="end" fontSize="13" fill="#526278">
            {(mid + (n * span) / 2).toFixed(4)}
          </text>
        </g>
      ))}
      <polyline
        fill="none"
        stroke="#087f73"
        strokeWidth="2.5"
        points={points.map((p) => p.x + ',' + p.y).join(' ')}
      />
      {points.map(({ x, y, label, row }, i) => (
        <g key={row.day + '-' + row.version}>
          <circle cx={x} cy={y} r="4" stroke="white" fill="#087f73">
            <title>
              {beijing(row.adopted)} · v{row.version} · {row.rate}
            </title>
          </circle>
          {(i === points.length - 1 || (i % Math.ceil(points.length / 6) === 0 && x < 490)) && (
            <text x={x} y="184" textAnchor="middle" fontSize="13" fill="#526278">
              {label}
            </text>
          )}
        </g>
      ))}
    </svg>
  )
}
