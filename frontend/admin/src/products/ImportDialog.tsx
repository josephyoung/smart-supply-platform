import { useRef, useState } from 'react'
import { Alert, App, Input, Upload } from 'antd'
import { ApiError } from '../../../shared/http'
import ActionButton from '../ActionButton'
import { consoleApi as api, upload } from '../api'
import { explain } from '../errors'
import { Dialog, Records } from '../ui'
import { applicable, needsPreview, quoteValue, type Line, type Preview } from './imports'
import './import.css'

const fields = [
  ['owner_floor_cny', '今日底价（CNY）'],
  ['domestic', '国内仓库存'],
  ['overseas', '海外仓库存'],
] as const

function change(line: Line, field: keyof Line['before']) {
  const current = quoteValue(line.before, field)
  const next = quoteValue(line.after, field)
  if (current === next)
    return (
      <span className="importValue">
        {current} <span className="quiet">不变</span>
      </span>
    )
  return (
    <span className="importValue">
      <span>{current}</span> <span aria-label="变为">→</span> <strong>{next}</strong>
    </span>
  )
}

export default function ImportDialog({ close, done }: { close: () => void; done: () => void }) {
  const [text, setText] = useState('')
  const [preview, setPreview] = useState<{ content: string; batch: Preview }>()
  const [problem, setProblem] = useState('')
  const [reading, setReading] = useState<'sample' | 'text' | 'file'>()
  const working = reading !== undefined
  const [applying, setApplying] = useState(false)
  const seq = useRef(0)
  const { message } = App.useApp()
  const batch = preview?.batch
  const id = applicable(batch, preview?.content ?? '', text)

  function edit(value: string) {
    seq.current++
    setText(value)
    setPreview(undefined)
    setReading(undefined)
    setProblem('')
  }
  async function read(source: 'sample' | 'text' | File) {
    const key = ++seq.current
    setPreview(undefined)
    setReading(typeof source === 'string' ? source : 'file')
    setProblem('')
    try {
      if (source === 'sample') {
        const sample = await api('get', '/admin/quote-imports/sample', {})
        if (key === seq.current) setText(sample.content)
        return
      }
      const content = source === 'text' ? text : await source.text()
      if (key !== seq.current) return
      setText(content)
      const result =
        source === 'text'
          ? await api('post', '/admin/quote-imports/preview', { body: { content } })
          : await upload('/admin/quote-imports/file', source)
      if (key === seq.current) setPreview({ content, batch: result })
    } catch (e) {
      if (key === seq.current) setProblem(explain(e))
    } finally {
      if (key === seq.current) setReading(undefined)
    }
  }
  return (
    <Dialog
      title="批量导入底价与库存"
      close={close}
      width={900}
      ok="确认导入"
      disabled={!id || working}
      submit={async () => {
        if (!id) return false
        setApplying(true)
        try {
          const result = await api('post', '/admin/quote-imports/{ident}/apply', {
            params: { ident: id },
          })
          message.success('已导入 ' + result.count + ' 个型号')
          done()
        } catch (e) {
          if (!(e instanceof ApiError) || e.status === 401 || e.status === 503) throw e
          if (needsPreview(e)) {
            setPreview(undefined)
            setProblem('原批次不可用，请核对后重新预览。')
            done()
          } else {
            setProblem(
              e.status === 0 ? '确认结果未知。再次确认将复用同一批次，不会重复应用。' : explain(e),
            )
          }
          return false
        } finally {
          setApplying(false)
        }
      }}
    >
      <div className="stack">
        <div className="tools">
          <ActionButton
            busy={reading === 'sample'}
            disabled={working || applying}
            onClick={() => read('sample')}
          >
            使用样例
          </ActionButton>
          <Upload
            showUploadList={false}
            accept=".csv,text/csv"
            disabled={working || applying}
            beforeUpload={(file) => {
              void read(file)
              return Upload.LIST_IGNORE
            }}
          >
            <ActionButton busy={reading === 'file'} disabled={working || applying}>
              选择 CSV 文件
            </ActionButton>
          </Upload>
          <span className="quiet">UTF-8 编码，按型号显示名精确匹配，区分大小写</span>
        </div>
        <Input.TextArea
          aria-label="CSV 内容"
          placeholder="型号,今日底价,国内仓库存,海外仓库存"
          rows={6}
          value={text}
          readOnly={applying}
          onChange={(e) => edit(e.target.value)}
        />
        <div className="spread">
          <span className="quiet">库存填 0 表示无货，留空将改为未知。对客价不变。</span>
          <ActionButton
            busy={reading === 'text'}
            disabled={!text.trim() || working || applying}
            onClick={() => read('text')}
          >
            预览
          </ActionButton>
        </div>
        {problem && <Alert title={problem} type="warning" />}
        {batch && (
          <>
            {batch.errors.length > 0 && (
              <Alert
                type="error"
                title="存在错误，整批无法导入"
                description={batch.errors.map((err, i) => (
                  <div key={i}>
                    第 {String(err.line)} 行　{String(err.error)}
                  </div>
                ))}
              />
            )}
            <div className="importPreview">
              <div className="spread">
                <h3>导入预览 · {batch.changes.length} 个型号</h3>
                <span className="quiet">
                  当前值 → <strong>导入后</strong>
                </span>
              </div>
              <Records
                rows={batch.changes as unknown as Line[]}
                id={(r) => r.line}
                empty="没有可导入的内容"
                columns={[
                  {
                    title: '型号',
                    render: (r) => (
                      <b>
                        第 {r.line} 行 · {r.name}
                      </b>
                    ),
                  },
                  ...fields.map(([field, title]) => ({
                    title,
                    num: true,
                    render: (r: Line) => change(r, field),
                  })),
                ]}
              />
            </div>
          </>
        )}
      </div>
    </Dialog>
  )
}
