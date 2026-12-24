import { useState } from 'react'
import { Alert, App, Button, Form, Input, InputNumber, Select } from 'antd'
import { events, sections, type Section, type Group } from '../../../shared/format'
import { useResource, type Scope } from '../../../shared/resource'
import { consoleApi as api, type Models } from '../api'
import Editor, { Rendered } from '../editor/Editor'
import { useRefresh } from '../hooks'
import { Dialog, Feedback, LinkButton, required, requiredValue } from '../ui'
import './board.css'

type Row = Models['Section']
type Target = { section: Section; id?: number; mode: 'edit' | 'view' | 'delete' }
const singular = (s: Section): s is 'intro' | 'overview' => s === 'intro' || s === 'overview'
const entries: Record<Group, string> = { strengths: '优势', credentials: '资质', exhibitions: '活动' }
const labels = Object.keys(sections) as Section[]

export default function Board() {
  const [target, set] = useState<Target>()
  const board = useResource('board', (scope) => api('get', '/admin/company', { scope }))
  useRefresh(board.reload)
  const data = board.data
  return (
    <section className="surface board">
      <Feedback result={board} />
      {data &&
        labels.map((section) => (
          <section key={section} className="chapter" aria-label={sections[section]}>
            <div className="spread">
              <h2>
                {sections[section]}{' '}
                {!singular(section) && <span className="quiet">{data.counts[section]} 项</span>}
              </h2>
              {singular(section) ? (
                <Button
                  type="link"
                  aria-label={'编辑' + sections[section]}
                  onClick={() => set({ section, id: data[section].id, mode: 'edit' })}
                >
                  编辑
                </Button>
              ) : (
                <Button
                  type="link"
                  aria-label={'新增' + entries[section]}
                  onClick={() => set({ section, mode: 'edit' })}
                >
                  新增
                </Button>
              )}
            </div>
            {singular(section) ? (
              data[section].markdown ? (
                <Rendered html={data[section].html} />
              ) : (
                <p className="quiet">暂未填写</p>
              )
            ) : data[section].length ? (
              data[section].map((item) => (
                <article className="companyRow" key={item.id}>
                  <div>
                    <strong>{item.title}</strong>
                    {item.date && (
                      <p className="quiet">
                        {item.date} · {item.type} · {item.place}
                      </p>
                    )}
                  </div>
                  <div className="actions">
                    <LinkButton onClick={() => set({ section, id: item.id, mode: 'view' })}>
                      查看
                    </LinkButton>
                    <LinkButton onClick={() => set({ section, id: item.id, mode: 'edit' })}>
                      编辑
                    </LinkButton>
                    <LinkButton danger onClick={() => set({ section, id: item.id, mode: 'delete' })}>
                      删除
                    </LinkButton>
                  </div>
                </article>
              ))
            ) : (
              <p className="quiet">暂无{sections[section]}</p>
            )}
          </section>
        ))}
      {target && <BoardDialog {...target} close={() => set(undefined)} done={board.reload} />}
    </section>
  )
}

async function read(section: Section, ident: number, scope?: Scope) {
  if (singular(section)) {
    const data = await api('get', '/admin/company/{section}', { params: { section }, scope })
    if ('items' in data) throw new Error('板块类型不一致')
    return data
  }
  return api('get', '/admin/company/{section}/items/{ident}', { params: { section, ident }, scope })
}

type Props = Target & { close: () => void; done: () => void }
function BoardDialog(props: Props) {
  const { section, id, mode, close, done } = props
  const source = useResource(id ? section + id : null, (scope) => read(section, id!, scope))
  const row = source.data
  const { message } = App.useApp()
  if (id && !row)
    return (
      <Dialog
        title={sections[section]}
        close={() => {
          close()
          if (source.error) done()
        }}
      >
        <Feedback result={source} />
      </Dialog>
    )
  if (mode === 'view' && row)
    return (
      <Dialog title={row.title} close={close} width={780}>
        {row.date && (
          <p className="help">
            {row.date} · {row.type} · {row.place}
          </p>
        )}
        <Rendered html={row.html} cover={section === 'strengths' ? row.cover : null} />
      </Dialog>
    )
  if (mode === 'delete' && row && !singular(section))
    return (
      <Dialog
        title={'删除' + entries[section]}
        close={close}
        danger
        ok="确认删除"
        submit={async () => {
          await api('delete', '/admin/company/{section}/items/{ident}', {
            params: { section, ident: row.id },
            query: { expected_version: row.version },
          })
          message.success('已删除' + entries[section])
          done()
        }}
        recover={() => {
          done()
          source.reload()
        }}
      >
        <p>确认删除「{row.title}」及其正文？已上传的图片会保留。</p>
      </Dialog>
    )
  return <EditContent {...props} initial={row} />
}

function EditContent({ section, initial, close, done }: Props & { initial?: Row }) {
  const [form] = Form.useForm<Models['Item']>()
  const [base, set] = useState(initial)
  const [busy, setBusy] = useState(false)
  const [gone, setGone] = useState(false)
  const title = Form.useWatch('title', form)
  const { message } = App.useApp()
  return (
    <Dialog<Models['Item']>
      form={form}
      close={close}
      width={1060}
      disabled={busy || gone}
      title={(base ? '编辑' : '新增') + sections[section]}
      initial={{
        title: initial?.title,
        markdown: initial?.markdown ?? '',
        icon: initial?.icon,
        sort: initial?.sort ?? 0,
        date: initial?.date,
        type: initial?.type as Models['Item']['type'],
        place: initial?.place,
      }}
      submit={async (v) => {
        if (singular(section)) {
          if (!base) throw new Error('原文尚未加载')
          await api('put', '/admin/company/{section}', {
            params: { section },
            body: { markdown: v.markdown, expected_version: base.version },
          })
        } else if (base) {
          await api('patch', '/admin/company/{section}/items/{ident}', {
            params: { section, ident: base.id },
            body: { ...v, expected_version: base.version },
          })
        } else await api('post', '/admin/company/{section}/items', { params: { section }, body: v })
        message.success(sections[section] + '已保存')
        done()
      }}
      recover={async (e) => {
        if (e.status === 404) {
          setGone(true)
          done()
        }
        if (base && e.code === 'stale_version') {
          set(await read(section, base.id))
          done()
        }
      }}
    >
      {base && base !== initial && (
        <Alert
          type="warning"
          title={'最新版本 v' + base.version + ' · ' + base.title}
          description={
            <details>
              <summary>对照已保存原文</summary>
              <pre className="pre">{base.markdown}</pre>
            </details>
          }
        />
      )}
      {!singular(section) && (
        <div className="formGrid">
          <Form.Item label="标题" name="title" rules={[required]}>
            <Input maxLength={300} autoFocus />
          </Form.Item>
          {section === 'exhibitions' ? (
            <>
              <Form.Item label="活动日期" name="date" rules={[required]}>
                <Input type="date" />
              </Form.Item>
              <Form.Item label="活动类型" name="type" rules={[requiredValue]}>
                <Select options={events.map((t) => ({ label: t, value: t }))} />
              </Form.Item>
              <Form.Item label="地点或平台" name="place" rules={[required]}>
                <Input maxLength={300} />
              </Form.Item>
            </>
          ) : (
            <>
              <Form.Item
                label="排序"
                name="sort"
                rules={[requiredValue, { type: 'integer', message: '请填写整数' }]}
              >
                <InputNumber />
              </Form.Item>
              {section === 'strengths' && (
                <Form.Item name="icon" label="图标">
                  <Select
                    allowClear
                    placeholder="无"
                    options={[
                      { label: '仓储', value: 'warehouse' },
                      { label: '保障', value: 'shield' },
                      { label: '全球', value: 'globe' },
                      { label: '资质', value: 'award' },
                      { label: '荣誉', value: 'trophy' },
                    ]}
                  />
                </Form.Item>
              )}
            </>
          )}
        </div>
      )}
      <Form.Item name="markdown" rules={[required]}>
        <Editor
          setBusy={setBusy}
          section={section}
          title={singular(section) ? sections[section] : title}
        />
      </Form.Item>
    </Dialog>
  )
}
