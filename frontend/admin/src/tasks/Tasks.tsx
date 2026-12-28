import { useState } from 'react'
import { Alert, App, Form, Radio, Select, Input, InputNumber } from 'antd'
import { beijing, publicationText, today } from '../../../shared/format'
import { consoleApi as api } from '../api'
import ActionButton from '../ActionButton'
import { explain } from '../errors'
import { Dialog, LinkButton, Pager, Records, requiredValue } from '../ui'

import { canRetry, type Kind, pending, type Run, type Runs } from './useRuns'

import { resultText, status, reason } from './results'
import { available, kinds, matchPlan, requestScope, type Plan, type Filter } from './plans'
import { KindFilter } from './Controls'

const statusTone: Record<string, string> = {
  已完成: 'success',
  执行中: 'running',
  排队中: 'queued',
  部分完成: 'warning',
  待复核: 'warning',
  未取得汇率: 'missing',
  未找到新价: 'missing',
  失败: 'error',
  已取消: 'neutral',
}

function RunStatus({ row }: { row: Run }) {
  const label = status(row)
  return (
    <span className="status runStatus" data-tone={statusTone[label]}>
      {label}
    </span>
  )
}

function RunNotice({ runs, only, toggle }: { runs: Runs; only: boolean; toggle: () => void }) {
  const ids = new Set(runs.batch)
  const rows = runs.rows.filter((r) => ids.has(r.id))
  const count = ids.size
  if (!count) return null
  const completed = rows.filter((row) => !pending(row))
  const summary = ['采集进度 ' + completed.length + ' / ' + count]
  if (rows.length && rows.every((r) => r.preview)) summary.push('仅预览，不发布')
  const totals = new Map<string, number>()
  for (const row of completed) {
    const label = status(row)
    totals.set(label, (totals.get(label) ?? 0) + 1)
  }
  for (const [label, n] of totals) summary.push(label + ' ' + n + ' 项')
  const added = completed.reduce(
    (sum, r) =>
      !r.preview && r.kind === 'news' && r.state === 'done' ? sum + Number(r.result.added ?? 0) : sum,
    0,
  )
  if (added) summary.push('新增资讯 ' + added + ' 条')
  return (
    <div className="runNotice spread" role="status">
      <span>{summary.join('　')}</span>
      <div className="actions">
        <LinkButton onClick={toggle}>{only ? '显示全部记录' : '只看本次'}</LinkButton>
        {completed.length === count && (
          <LinkButton
            onClick={() => {
              if (only) toggle()
              runs.dismiss()
            }}
          >
            收起
          </LinkButton>
        )}
      </div>
    </div>
  )
}

export function Tasks({
  runs,
  reload,
  scope,
  resetScope,
  initialBatch,
  plans,
  labels,
  skus,
}: {
  runs: Runs
  reload: () => void
  scope?: Plan
  resetScope: () => void
  initialBatch: boolean
  plans: Plan[]
  labels: Map<string, string>
  skus: Map<string, string>
}) {
  const [filter, select] = useState<Filter>(scope?.kind ?? 'all')
  const [only, batch] = useState(initialBatch)
  const [q, search] = useState('')
  const [state, choose] = useState('')
  const [page, setPage] = useState(1)
  const [view, setView] = useState<Run>()
  const [retry, setRetry] = useState<Run>()
  const size = 12
  function target(row: Run) {
    if (row.kind === 'fx') return '美元兑人民币 · ' + row.target
    if (row.kind === 'news') return matchPlan(plans, 'news', row.target)?.name ?? row.target
    return [row.sku && (skus.get(row.sku) ?? row.sku), labels.get(row.target) ?? row.target]
      .filter(Boolean)
      .join(' · ')
  }
  function reset() {
    resetScope()
    select('all')
    search('')
    choose('')
    batch(false)
    setPage(1)
  }
  const ids = new Set(runs.batch)
  const visible = runs.rows.filter(
    (r) =>
      (!only || ids.has(r.id)) &&
      (filter === 'all' || r.kind === filter) &&
      (!scope || (r.kind === scope.kind && (r.kind === 'fx' || r.target === scope.id))) &&
      (!state || state === status(r)) &&
      target(r).toLowerCase().includes(q.trim().toLowerCase()),
  )
  const canRun = retry && matchPlan(plans, retry.kind, retry.target)
  return (
    <>
      <RunNotice
        runs={runs}
        only={only}
        toggle={() => {
          reset()
          batch(!only)
        }}
      />
      <div className="toolbar">
        <KindFilter
          value={filter}
          onChange={(v) => {
            select(v)
            resetScope()
            setPage(1)
          }}
        />
        <div className="tools runFilters">
          <Input
            aria-label="查找任务目标"
            placeholder="查找任务目标"
            allowClear
            value={q}
            onChange={(e) => {
              search(e.target.value)
              setPage(1)
            }}
          />
          <Select
            aria-label="筛选任务状态"
            value={state}
            options={[
              { value: '', label: '全部状态' },
              ...Array.from(new Set(runs.rows.map(status)), (value) => ({ label: value, value })),
            ]}
            onChange={(v) => {
              choose(v)
              setPage(1)
            }}
          />
          <LinkButton onClick={reset}>重置</LinkButton>
          <ActionButton type="link" size="small" busy={runs.loading} onClick={reload}>
            刷新
          </ActionButton>
        </div>
      </div>
      {scope && (
        <div className="toolbar">
          仅看目标　{scope.name}
          <LinkButton onClick={reset}>取消限定</LinkButton>
        </div>
      )}
      {runs.error && <Alert type="error" title={explain(runs.error)} />}
      <Records
        rows={visible.slice((page - 1) * size, page * size)}
        id={(r) => r.id}
        loading={runs.loading}
        empty="暂无采集任务"
        columns={[
          {
            title: '任务目标',
            render: (r) => (
              <>
                <b>{target(r)}</b>
                <div className="quiet">
                  {kinds[r.kind as Kind]} · {r.preview ? '预览' : '正式采集'} · v{r.version}
                </div>
              </>
            ),
          },
          { title: '提交时间（北京）', render: (r) => beijing(r.created) },
          {
            title: '状态',
            render: (r) => <RunStatus row={r} />,
          },
          { title: '结果摘要', render: resultText },
          {
            title: '操作',
            actions: true,
            render: (r) => (
              <div className="actions">
                <LinkButton onClick={() => setView(r)}>详情</LinkButton>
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
          recover={reload}
          close={() => setRetry(undefined)}
          disabled={!canRun || !available(canRun)}
          ok="确认重试"
          submit={async () => {
            await runs.retry(retry)
            reset()
            batch(true)
          }}
        >
          <p>
            {!canRun || !available(canRun)
              ? '请先在定时计划中启用并配置该目标。'
              : '沿用原任务的临时指令和单次回溯。'}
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
          <div className="tools">
            <RunStatus row={row} />
            <b>{resultText(row)}</b>
          </div>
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

type RunFields = {
  kind: Kind
  target?: string
  sku?: string
  preview: boolean
  prompt_override?: string
  backfill_days?: number
}
export function StartRun({
  plan,
  plans,
  models,
  sku,
  runs,
  close,
  reload,
  submitted,
}: {
  plan: Plan
  plans: Plan[]
  models: { name: string; sku: string }[]
  sku: string
  runs: Runs
  close: () => void
  reload: () => void
  submitted: () => void
}) {
  const [form] = Form.useForm<RunFields>()
  const kind = Form.useWatch('kind', form) ?? plan.kind
  const target = Form.useWatch('target', form)
  const product = Form.useWatch('sku', form)
  const preview = Form.useWatch('preview', form) ?? false
  const { message } = App.useApp()
  const options = plans
    .filter((p) => p.kind === kind && available(p))
    .map((p) => ({ value: p.id, label: p.name }))
  if (options.length > 1)
    options.push({ value: '*', label: kind === 'market' ? '全部可采集区域' : '全部已启用来源' })
  const products = models.map((p) => ({ value: p.sku, label: p.name + '（' + p.sku + '）' }))
  if (products.length) products.push({ value: '*', label: '全部启用型号' })
  const scope = requestScope(kind, plans, models, target, product)
  return (
    <Dialog<RunFields>
      title="立即采集"
      form={form}
      close={close}
      initial={{
        kind: plan.kind,
        target: plan.id,
        sku: models.find((p) => p.sku === sku)?.sku ?? models[0]?.sku,
        preview: false,
      }}
      disabled={!scope}
      ok={preview ? '开始预览' : '确认正式采集'}
      submit={async (v) => {
        const selection = requestScope(v.kind, plans, models, v.target, v.sku)
        if (!selection) throw new Error('请重新选择可用目标')
        const prompt = v.prompt_override?.trim()
        const common = {
          preview: v.preview,
          ...(v.preview && prompt ? { prompt_override: prompt } : {}),
        }
        const ids =
          v.kind === 'fx'
            ? await api('post', '/admin/fx-runs', { body: common })
            : v.kind === 'market'
              ? await api('post', '/admin/market-runs', {
                  body: { ...common, sku: selection.sku, region: selection.region },
                })
              : await api('post', '/admin/news-runs', {
                  body: {
                    ...common,
                    source_id: selection.source_id,
                    ...(v.backfill_days == null ? {} : { backfill_days: v.backfill_days }),
                  },
                })
        runs.track(ids)
        submitted()
        message.success('已提交 ' + ids.job_ids.length + ' 个任务')
      }}
      recover={reload}
    >
      <Form.Item name="kind" label="采集类型" rules={[requiredValue]}>
        <Select
          options={Object.entries(kinds).map(([value, label]) => ({ value, label }))}
          onChange={(v) => form.setFieldValue('target', v === plan.kind ? plan.id : undefined)}
        />
      </Form.Item>
      {kind === 'fx' ? (
        <p>当日美元兑人民币 · {today()}（北京）</p>
      ) : (
        <>
          {kind === 'market' && (
            <Form.Item name="sku" label="商品型号" rules={[requiredValue]}>
              <Select
                allowClear
                showSearch={{ optionFilterProp: 'label' }}
                options={products}
                placeholder="请选择启用型号"
              />
            </Form.Item>
          )}
          <Form.Item
            name="target"
            label={kind === 'market' ? '区域' : '资讯来源'}
            rules={[requiredValue]}
          >
            <Select allowClear options={options} placeholder="请选择已启用的目标" />
          </Form.Item>
          {kind === 'news' && (
            <Form.Item
              name="backfill_days"
              label="本次重新回溯（天，留空自动采集）"
              rules={[{ type: 'integer', min: 1, max: 3650 }]}
            >
              <InputNumber min={1} max={3650} />
            </Form.Item>
          )}
        </>
      )}
      <Form.Item name="preview" label="运行方式">
        <Radio.Group
          options={[
            { value: false, label: '正式采集' },
            { value: true, label: '仅预览' },
          ]}
        />
      </Form.Item>
      {preview && (
        <Form.Item name="prompt_override" label="临时提示词（仅预览）">
          <Input.TextArea rows={3} />
        </Form.Item>
      )}
      <Alert
        showIcon
        type={preview ? 'info' : 'warning'}
        title={
          scope
            ? [
                kind === 'market' && products.find((p) => p.value === product)?.label,
                kind === 'fx' ? '当日汇率' : options.find((p) => p.value === target)?.label,
                '本次涉及 ' + scope.count + ' 项',
                preview ? '仅预览，不发布' : '正式采集并保存结果，不修改计划',
              ]
                .filter(Boolean)
                .join(' · ')
            : '请先选择可用的采集目标'
        }
      />
    </Dialog>
  )
}
