import { useState } from 'react'
import { Alert, App, Form, Radio, Select, Input, InputNumber } from 'antd'
import { beijing, publicationText, priceRange } from '../../../shared/format'
import { consoleApi as api } from '../api'
import ActionButton from '../ActionButton'
import { explain } from '../errors'
import { Dialog, LinkButton, Pager, Records, requiredValue } from '../ui'
import { Controls } from './Controls'
import { canRetry, type Kind, pending, type Run, type Runs } from './useRuns'

const stateText: Record<string, string> = {
  queued: '排队中',
  running: '处理中',
  done: '已完成',
  failed: '失败',
  cancelled: '已取消',
}
const reasons: Record<string, string> = {
  incomplete_scan: '仍有来源未扫描完成',
  review_incomplete: '报价复核未完成',
  token_budget_reached: '已达到模型预算',
  budget_reached: '已达到本批预算',
  outside_collection_window: '超出采集时间范围',
  invalid_article_fields: '部分资讯字段无效',
  no_price: '未取得可用报价',
  agent_timeout: '采集超时',
  rate_limited: '上游限流',
  missing_model_configuration: '缺少模型配置',
  configuration_changed: '配置已变更，请按新配置提交',
  install_pi_runtime: '需安装 Pi 运行时',
}
export function reason(value: unknown) {
  const code = typeof value === 'string' ? value : ''
  return Object.hasOwn(reasons, code) ? reasons[code] : '未能完成，请核对配置及采集服务'
}

function resultText(row: Run) {
  if (pending(row))
    return Date.now() - Date.parse(row.created) > 180000
      ? '等待较久，请查看采集设置与运行状态。'
      : '等待结果'
  const { result: r } = row
  if (row.state === 'cancelled') return '请按最新配置重新提交'
  if (row.state !== 'done') return reason(r.reason)
  const partial =
    r.outcome === 'partial' ? '部分完成 · ' + reason(r.reason || r.continuation_stopped) + ' · ' : ''
  if (row.kind === 'market') {
    const q = r.quote
    if (
      r.status === 'quoted' &&
      q &&
      typeof q === 'object' &&
      'amount' in q &&
      'currency' in q &&
      typeof q.amount === 'string'
    )
      return (
        partial +
        String(q.currency) +
        ' ' +
        priceRange(
          q.amount,
          'amount_max' in q && typeof q.amount_max === 'string' ? q.amount_max : null,
        )
      )
    return partial + (r.status === 'review_pending' ? '复核未完成' : '本次未找到新价')
  }
  if (row.kind === 'fx') {
    const crosses = Array.isArray(r.applied_crosses) ? r.applied_crosses.join('、') : ''
    if (r.status === 'missing') return partial + '本次未查到汇率'
    const state =
      r.applied === 'updated'
        ? '已更新'
        : r.applied === 'unchanged'
          ? '汇率未变'
          : r.applied === 'manual_preserved'
            ? '保留人工汇率'
            : ''
    return (
      partial +
      [
        r.cross_currency ? '交叉汇率 ' + r.cross_currency : r.rate,
        r.source_day,
        state,
        crosses && '已采用 ' + crosses,
      ]
        .filter(Boolean)
        .join(' · ')
    )
  }
  if (row.preview) return partial + `候选 ${Array.isArray(r.items) ? r.items.length : 0} 条`
  return (
    partial +
    `新增 ${r.added ?? 0} 条，重复 ${r.duplicates ?? 0} 条，遗漏 ${r.omitted_count ?? 0} 条，排除 ${r.excluded_count ?? 0} 条`
  )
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
    '已完成 ' + rows.filter((r) => r.state === 'done' && r.result.outcome !== 'partial').length,
    '部分完成 ' + rows.filter((r) => r.state === 'done' && r.result.outcome === 'partial').length,
    '已取消 ' + rows.filter((r) => r.state === 'cancelled').length,
    '已取得报价 ' +
      rows.filter((r) => r.kind === 'market' && r.state === 'done' && r.result.status === 'quoted')
        .length,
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
  reload,
  skus = {},
}: {
  runs: Runs
  reload: () => void
  targets: Record<string, string>
  skus?: Record<string, string>
}) {
  const [filter, select] = useState('all')
  const visible = runs.rows.filter((row) => filter === 'all' || row.kind === filter)
  const [page, setPage] = useState(1)
  const [view, setView] = useState<Run>()
  const [retry, setRetry] = useState<Run>()
  const size = 12
  const target = (row: Run) =>
    row.kind === 'fx'
      ? '汇率 · ' + row.target
      : [
          row.sku && (Object.hasOwn(skus, row.sku) ? skus[row.sku] : row.sku),
          Object.hasOwn(targets, row.target) ? targets[row.target] : row.target,
        ]
          .filter(Boolean)
          .join(' · ')
  return (
    <>
      <div className="toolbar">
        <h2>采集任务</h2>
        {runs.rows.some((r) => r.kind === 'fx' || r.kind === 'market') && (
          <Select
            aria-label="任务类型"
            value={filter}
            onChange={(v) => {
              select(v)
              setPage(1)
            }}
            options={[
              { value: 'all', label: '全部任务' },
              { value: 'market', label: '市场采集' },
              { value: 'fx', label: '汇率采集' },
            ]}
          />
        )}
        <Controls
          reload={() => {
            reload()
            runs.reload()
          }}
        />
        <ActionButton busy={runs.loading} onClick={runs.reload}>
          刷新任务
        </ActionButton>
      </div>
      {runs.error && <Alert type="error" title={explain(runs.error)} />}
      <Records
        rows={visible.slice((page - 1) * size, page * size)}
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
                {canRetry(r) && <LinkButton onClick={() => setRetry(r)}>重试</LinkButton>}
              </div>
            ),
          },
        ]}
      />
      <Pager page={page} setPage={setPage} total={visible.length} size={size} />
      {view && (
        <RunDetails
          row={runs.rows.find((r) => r.id === view.id) ?? view}
          target={target(view)}
          close={() => setView(undefined)}
        />
      )}
      {retry && (
        <Dialog
          title="重试采集任务"
          recover={() => {
            runs.reload()
            reload()
          }}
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
          <div className="quiet">
            任务 ID　{row.id} {row.model_revision != null && ' · 型号 v' + row.model_revision}{' '}
            {row.prompt_version != null && ' · 指令 v' + row.prompt_version}{' '}
            {row.news_backfill_days && ' · 回溯 ' + row.news_backfill_days + ' 天'}
          </div>
        </div>
        <p>
          开始　{beijing(row.started)}　　结束　{beijing(row.finished)}　　尝试 {row.attempts} 次
        </p>
        {row.kind === 'fx' && typeof result.url === 'string' && /^https?:\/\//.test(result.url) && (
          <a href={result.url} target="_blank" rel="noreferrer">
            汇率来源
          </a>
        )}
        {Array.isArray(result.unresolved) &&
          result.unresolved.map((v, i) =>
            v && typeof v === 'object' && typeof v.reason === 'string' ? (
              <p key={i}>
                未完成项 {i + 1} · {reason(v.reason)}
              </p>
            ) : null,
          )}
        {row.preview && <p className="quiet">本次预览不发布结果。</p>}
        {Array.isArray(result.items) &&
          result.items
            .filter((item) => item && typeof item === 'object')
            .map((item, i) => (
              <article key={i} className="record">
                <h3>{String(item.title)}</h3>
                <div className="quiet">
                  {String(item.source_name ?? '')}　
                  {publicationText({
                    publication_display:
                      typeof item.publication_display === 'string' ? item.publication_display : null,
                    published_on: typeof item.published_on === 'string' ? item.published_on : null,
                    published_at: typeof item.published_at === 'string' ? item.published_at : null,
                  })}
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
  kind: Kind
  close: () => void
  runs: Runs
  options: { value: string; label: string }[]
  preset?: string
  product?: { name: string; sku: string }
  reload: () => void
}
export function StartRun({ kind, close, runs, options, preset, product, reload }: RunProps) {
  const [form] = Form.useForm<{
    target: string
    preview: boolean
    prompt_override?: string
    backfill_days?: number
  }>()
  const target = Form.useWatch('target', form)
  const preview = Form.useWatch('preview', form) ?? true
  const { message } = App.useApp()
  const selected = options.find((opt) => opt.value === target)
  return (
    <Dialog
      form={form}
      title={kind === 'fx' ? '采集汇率' : product ? '采集参考价' : '抓取资讯'}
      close={close}
      initial={{ target: preset ?? options[0]?.value, preview: true }}
      ok={preview ? '开始预览' : '确认正式采集'}
      disabled={!selected}
      submit={async (values) => {
        if (!values.target || !options.some((opt) => opt.value === values.target))
          throw new Error('请明确选择采集目标')
        if (kind === 'market' && !product?.sku) throw new Error('请重新选择型号和区域')
        const prompt = values.prompt_override?.trim()
        const common = {
          preview: values.preview,
          ...(values.preview && prompt ? { prompt_override: prompt } : {}),
        }
        const ids =
          kind === 'fx'
            ? await api('post', '/admin/fx-runs', { body: common })
            : kind === 'market'
              ? await api('post', '/admin/market-runs', {
                  body: {
                    ...common,
                    sku: product!.sku,
                    ...(values.target === '*' ? {} : { region: values.target }),
                  },
                })
              : await api('post', '/admin/news-runs', {
                  body: {
                    ...common,
                    source_id: values.target,
                    ...(values.backfill_days == null ? {} : { backfill_days: values.backfill_days }),
                  },
                })
        runs.track(ids)
        message.success('已提交 ' + ids.job_ids.length + ' 个任务')
      }}
      recover={(e) => {
        if ([404, 409].includes(e.status)) {
          reload()
          runs.reload()
        }
      }}
    >
      {product && (
        <p className="help">
          型号　{product.name}（{product.sku}）
        </p>
      )}
      <Form.Item
        name="target"
        label={kind === 'fx' ? '币种' : product ? '区域' : '资讯来源'}
        rules={[requiredValue]}
      >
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
      {preview && (
        <Form.Item name="prompt_override" label="临时提示词（仅预览）">
          <Input.TextArea rows={3} />
        </Form.Item>
      )}
      {kind === 'news' && (
        <Form.Item
          name="backfill_days"
          label="本次重新回溯（天，留空自动采集）"
          rules={[{ type: 'integer', min: 1, max: 3650 }]}
        >
          <InputNumber min={1} max={3650} />
        </Form.Item>
      )}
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
