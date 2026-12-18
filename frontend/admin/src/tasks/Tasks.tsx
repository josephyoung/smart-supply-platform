import { useState } from 'react'
import { Alert, App, Form, Radio, Select } from 'antd'
import { beijing, regions, type Region } from '../../../shared/format'
import { consoleApi as api } from '../api'
import ActionButton from '../ActionButton'
import { explain } from '../errors'
import { Dialog, LinkButton, Pager, Records, requiredValue } from '../ui'
import { pending, type Run, type Runs } from './useRuns'

const stateText: Record<string, string> = {
  queued: '排队中',
  running: '处理中',
  done: '成功',
  failed: '失败',
  cancelled: '已取消',
}
const reasons: Record<string, string> = {
  agent_timeout: '采集超时',
  rate_limited: '上游限流',
  missing_model_configuration: '缺少模型配置',
  configuration_changed: '配置已变更，请按新配置提交',
  install_pi_runtime: '需安装 Pi 运行时',
}
export function reason(value: unknown) {
  const code = typeof value === 'string' ? value : ''
  return reasons[code] || code || '暂无原因'
}

function resultText(row: Run) {
  if (pending(row))
    return Date.now() - Date.parse(row.created) > 180000
      ? '等待较久，可稍后回来查看或检查 worker。'
      : '等待结果'
  const { result: r } = row
  if (row.state !== 'done') return reason(r.reason)
  if (row.kind === 'market') {
    const quote = r.quote as { currency: string; amount: string } | undefined
    return r.status === 'quoted' && quote ? `${quote.currency} ${quote.amount}` : '未找到可信报价'
  }
  if (row.preview) return `候选 ${Array.isArray(r.items) ? r.items.length : 0} 条`
  return `新增 ${r.added ?? 0} 条，重复 ${r.duplicates ?? 0} 条`
}

export function RunNotice({ runs, open }: { runs: Runs; open: () => void }) {
  if (runs.error)
    return (
      <Alert
        showIcon
        type="error"
        title={explain(runs.error)}
        action={
          <ActionButton busy={runs.loading} onClick={runs.reload}>
            刷新任务
          </ActionButton>
        }
      />
    )
  const ids = new Set(runs.batch)
  const rows = runs.rows.filter((r) => (ids.size ? ids.has(r.id) : pending(r)))
  const count = ids.size || rows.length
  if (!count) return null
  const completed = rows.filter((row) => !pending(row))
  const failed = rows.filter((r) => r.state === 'failed').length
  const added = rows.filter((r) => !r.preview && r.kind === 'news' && r.state === 'done')
  const summary = [
    '采集进度 ' + completed.length + ' / ' + count,
    failed ? '失败 ' + failed + ' 项' : '',
    added.length
      ? '新增资讯 ' + added.reduce((n, r) => n + Number(r.result.added ?? 0), 0) + ' 条'
      : '',
  ].filter(Boolean)
  return (
    <div className="runNotice spread" role="status">
      <span>{summary.join('　')}</span>
      <LinkButton onClick={open}>查看任务</LinkButton>
    </div>
  )
}

export function Tasks({
  runs,
  targets,
  skus = {},
}: {
  runs: Runs
  targets: Record<string, string>
  skus?: Record<string, string>
}) {
  const [page, setPage] = useState(1)
  const [view, setView] = useState<Run>()
  const [retry, setRetry] = useState<Run>()
  const size = 12
  const target = (row: Run) =>
    [row.sku && (skus[row.sku] || row.sku), targets[row.target] || row.target]
      .filter(Boolean)
      .join(' · ')
  return (
    <>
      <div className="toolbar">
        <h2>采集任务</h2>
        <ActionButton busy={runs.loading} onClick={runs.reload}>
          刷新任务
        </ActionButton>
      </div>
      {runs.error && <Alert type="error" title={explain(runs.error)} />}
      <Records
        rows={runs.rows.slice((page - 1) * size, page * size)}
        id={(r) => r.id}
        loading={runs.loading}
        empty="暂无采集任务"
        columns={[
          {
            title: '目标',
            render: (r) => (
              <>
                <b>{target(r)}</b>
                <div className="quiet">
                  {r.preview ? '预览' : '正式采集'} · v{r.version}
                </div>
              </>
            ),
          },
          { title: '提交时间（北京）', render: (r) => beijing(r.created) },
          {
            title: '状态',
            render: (r) => (
              <span className={r.state === 'failed' ? 'danger' : ''}>
                {stateText[r.state] || r.state}
              </span>
            ),
          },
          { title: '结果', render: resultText },
          {
            title: '操作',
            actions: true,
            render: (r) => (
              <div className="actions">
                <LinkButton onClick={() => setView(r)}>查看</LinkButton>
                {r.state === 'failed' && <LinkButton onClick={() => setRetry(r)}>重试</LinkButton>}
              </div>
            ),
          },
        ]}
      />
      <Pager page={page} setPage={setPage} total={runs.rows.length} size={size} />
      {view && (
        <RunDetails
          row={runs.rows.find((r) => r.id === view.id) ?? view}
          target={target(view)}
          close={() => setView(undefined)}
        />
      )}
      {retry && (
        <Dialog
          title="重试失败任务"
          close={() => setRetry(undefined)}
          ok="确认重试"
          submit={async () => {
            await runs.retry(retry)
            setPage(1)
          }}
        >
          <p>
            按当前配置重新{retry.preview ? '预览' : '正式采集'}「{target(retry)}」，将跟踪新任务。
          </p>
        </Dialog>
      )}
    </>
  )
}

function RunDetails({ row, target, close }: { row: Run; target: string; close: () => void }) {
  const { result } = row
  return (
    <Dialog title={target + ' · ' + (row.preview ? '预览' : '正式采集')} close={close} width={760}>
      <div className="stack">
        <div>
          <b>
            {stateText[row.state]}　{resultText(row)}
          </b>
          <div className="quiet">任务 ID　{row.id}</div>
        </div>
        <p>
          开始　{beijing(row.started)}　　结束　{beijing(row.finished)}　　尝试 {row.attempts} 次
        </p>
        {row.preview && <p className="quiet">本次预览不发布结果。</p>}
        {Array.isArray(result.items) &&
          result.items.map((item, i) => (
            <article key={i} className="record">
              <h3>{String(item.title)}</h3>
              <div className="quiet">
                {String(item.source_name ?? '')}　{beijing(item.published_at)}
              </div>
              <p>{String(item.summary ?? '')}</p>
              <p>{String(item.body ?? '')}</p>
            </article>
          ))}
        {result.quote != null && (
          <pre className="evidence">{JSON.stringify(result.quote, null, 2)}</pre>
        )}
        {Array.isArray(result.article_ids) && (
          <p>资讯编号　{result.article_ids.join('、') || '暂无'}</p>
        )}
      </div>
    </Dialog>
  )
}

type RunProps = {
  close: () => void
  runs: Runs
  options: { value: string; label: string }[]
  preset?: string
  product?: { name: string; sku: string }
  reload: () => void
}
export function StartRun({ close, runs, options, preset, product, reload }: RunProps) {
  const [form] = Form.useForm<{ target: string; preview: boolean }>()
  const target = Form.useWatch('target', form)
  const preview = Form.useWatch('preview', form) ?? true
  const { message } = App.useApp()
  const selected = options.find((opt) => opt.value === target)
  return (
    <Dialog
      form={form}
      title={product ? '采集参考价' : '抓取资讯'}
      close={close}
      initial={{ target: preset ?? options[0]?.value, preview: true }}
      ok={preview ? '开始预览' : '确认正式采集'}
      disabled={!selected}
      submit={async (values) => {
        if (!values.target || !options.some((opt) => opt.value === values.target))
          throw new Error('请明确选择采集目标')
        if (product && (!product.sku || !Object.hasOwn(regions, values.target)))
          throw new Error('请重新选择型号和区域')
        const ids = product
          ? await api('post', '/admin/market-runs', {
              body: { sku: product.sku, region: values.target as Region, preview: values.preview },
            })
          : await api('post', '/admin/news-runs', {
              body: { source_id: values.target, preview: values.preview },
            })
        runs.track(ids)
        message.success('已提交 ' + ids.job_ids.length + ' 个任务')
      }}
      recover={(e) => {
        if ([404, 409].includes(e.status)) reload()
      }}
    >
      {product && (
        <p className="help">
          型号　{product.name}（{product.sku}）
        </p>
      )}
      <Form.Item name="target" label={product ? '区域' : '资讯来源'} rules={[requiredValue]}>
        <Select options={options} placeholder="请选择启用的目标" />
      </Form.Item>
      <Form.Item name="preview" label="采集方式" rules={[requiredValue]}>
        <Radio.Group
          options={[
            { value: true, label: '预览' },
            { value: false, label: '正式采集' },
          ]}
        />
      </Form.Item>
      <Alert
        type={preview ? 'info' : 'warning'}
        showIcon
        title={[product?.name, selected?.label, preview ? '仅预览，不发布' : '正式采集并保存结果']
          .filter(Boolean)
          .join(' · ')}
      />
    </Dialog>
  )
}
