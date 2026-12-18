import { useState } from 'react'
import { Button } from 'antd'
import { beijing, regions, type Region } from '../../../shared/format'
import { useResource } from '../../../shared/resource'
import { consoleApi as api } from '../api'
import { Dialog, Feedback, Records } from '../ui'
import { reason } from '../tasks/Tasks'

export default function History({
  sku,
  region,
  name,
  close,
}: {
  sku: string
  region: Region
  name?: string
  close: () => void
}) {
  const [offset, setOffset] = useState(0)
  const limit = 20
  const result = useResource(String(offset), (scope) =>
    api('get', '/admin/products/{sku}/references/{region}/history', {
      params: { sku, region },
      query: { offset, limit },
      scope,
    }),
  )
  return (
    <Dialog title={`采集历史 · ${name || sku} · ${regions[region]}`} close={close} width={860}>
      <Feedback result={result} />
      {result.data && (
        <Records
          rows={result.data}
          id={(r) => r.id}
          empty="该区域尚无采集历史"
          columns={[
            {
              title: '采集时间（北京）',
              render: (r) => (
                <>
                  <b>{beijing(r.collected_at)}</b>
                  <div className="quiet">规则 v{r.rule_version}</div>
                </>
              ),
            },
            { title: '到期时间', render: (r) => beijing(r.expires) },
            {
              title: '结果',
              render: (r) =>
                r.state === 'quoted' ? '已报价' : r.state === 'missing' ? '无可信报价' : '失败',
            },
            {
              title: '来源与回执',
              render: (r) => {
                const quote = r.evidence.quote as Record<string, string> | undefined
                return (
                  <>
                    {quote ? (
                      <div>
                        {quote.merchant} · {quote.currency} {quote.amount}
                        <div className="quiet">报价　{quote.source_quoted_at || '暂无'}</div>
                      </div>
                    ) : (
                      reason(r.evidence.reason)
                    )}
                    <details>
                      <summary>查看回执</summary>
                      <pre className="evidence">{JSON.stringify(r.evidence, null, 2)}</pre>
                    </details>
                  </>
                )
              },
            },
          ]}
        />
      )}
      {(offset > 0 || result.data?.length === limit) && (
        <div className="tools pager">
          <Button disabled={offset === 0} onClick={() => setOffset(offset - limit)}>
            上一页
          </Button>
          <Button disabled={result.data?.length !== limit} onClick={() => setOffset(offset + limit)}>
            下一页
          </Button>
        </div>
      )}
    </Dialog>
  )
}
