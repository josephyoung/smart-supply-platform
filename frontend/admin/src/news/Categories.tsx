import { useState } from 'react'
import { Alert, App, Button, Form, Input, InputNumber, Select, Switch } from 'antd'
import { consoleApi as api, type Models } from '../api'
import { Dialog, LinkButton, Records, Status, required, requiredValue } from '../ui'

export type Category = Models['Stats']
type Props = {
  rows: Category[]
  preview: Models['CategoryName'][]
  refresh: () => void
  drill: (id: string) => void
}
export default function Categories({ rows, preview, refresh, drill }: Props) {
  const [edit, setEdit] = useState<Category | 'new'>()
  const [remove, setRemove] = useState<Category>()
  const { message } = App.useApp()
  const [toggle, setToggle] = useState<Category>()
  return (
    <>
      <div className="toolbar">
        <h2>资讯分类</h2>
        <Button type="primary" onClick={() => setEdit('new')}>
          新增分类
        </Button>
      </div>
      <div className="categoryPreview">
        <h3>前台分类预览</h3>
        <div className="tools">
          {preview.map((entry) => (
            <span key={entry.id}>{entry.name}</span>
          ))}
        </div>
      </div>
      <Records
        rows={rows}
        id={(r) => r.id}
        empty="暂无分类"
        columns={[
          { title: '分类名称', render: (r) => <b>{r.name}</b> },
          { title: '描述', render: (r) => r.description || '暂无', width: '31%' },
          { title: '排序', render: (r) => r.sort, num: true },
          {
            title: '关联资讯',
            render: (r) => <LinkButton onClick={() => drill(r.id)}>{r.total}</LinkButton>,
            num: true,
          },
          { title: '状态', render: (r) => <Status active={r.enabled} /> },
          {
            title: '操作',
            actions: true,
            render: (r) => (
              <div className="actions">
                <LinkButton onClick={() => setEdit(r)}>编辑</LinkButton>
                <LinkButton onClick={() => setToggle(r)}>{r.enabled ? '停用' : '启用'}</LinkButton>
                <LinkButton danger onClick={() => setRemove(r)}>
                  删除
                </LinkButton>
              </div>
            ),
          },
        ]}
      />
      {edit && (
        <EditCategory
          initial={edit === 'new' ? undefined : edit}
          close={() => setEdit(undefined)}
          refresh={refresh}
        />
      )}
      {remove && (
        <RemoveCategory
          row={remove}
          categories={rows}
          close={() => setRemove(undefined)}
          refresh={refresh}
        />
      )}
      {toggle && (
        <Dialog
          title={(toggle.enabled ? '停用' : '启用') + '分类'}
          close={() => setToggle(undefined)}
          ok="确认"
          submit={async () => {
            await api('patch', '/admin/news-categories/{ident}', {
              params: { ident: toggle.id },
              body: { expected_version: toggle.version, enabled: !toggle.enabled },
            })
            message.success('已更新分类状态')
            refresh()
          }}
          recover={(e) => {
            refresh()
            if (e.status === 404 || e.code === 'stale_version') {
              setToggle(undefined)
              message.warning('分类已变更，请核对列表后重新选择。')
            }
          }}
        >
          <p>
            确认{toggle.enabled ? '停用' : '启用'}「{toggle.name}」？已有资讯的归属和上下架状态将保留。
          </p>
        </Dialog>
      )}
    </>
  )
}

type Edits = { close: () => void; refresh: () => void }
function EditCategory({ initial, close, refresh }: Edits & { initial?: Category }) {
  const { message } = App.useApp()
  const [base, setBase] = useState(initial)
  return (
    <Dialog<Models['Category-Input']>
      title={base ? '编辑分类' : '新增分类'}
      close={close}
      initial={initial ?? { enabled: true }}
      submit={async (v) => {
        const body = {
          name: v.name,
          description: v.description || '',
          enabled: v.enabled,
          sort: v.sort ?? null,
        }
        if (base)
          await api('patch', '/admin/news-categories/{ident}', {
            params: { ident: base.id },
            body: { ...body, expected_version: base.version },
          })
        else await api('post', '/admin/news-categories', { body })
        message.success('分类已保存')
        refresh()
      }}
      recover={async (e) => {
        refresh()
        if (base && e.code === 'stale_version') {
          const list = await api('get', '/admin/news-categories', {})
          const latest = list.items.find((r) => r.id === base.id)
          if (latest) setBase(latest)
        }
      }}
    >
      {base && base !== initial && (
        <Alert
          title={`当前 v${base.version} · ${base.name} · 排序 ${base.sort} · ${base.enabled ? '启用' : '停用'}`}
          description={base.description}
          type="warning"
        />
      )}
      <Form.Item name="name" label="分类名称" rules={[required]}>
        <Input maxLength={300} autoFocus />
      </Form.Item>
      <Form.Item name="description" label="分类描述">
        <Input.TextArea placeholder="供抓取时判断主分类" rows={3} />
      </Form.Item>
      <div className="formGrid">
        <Form.Item
          name="sort"
          label="排序"
          rules={[{ type: 'integer', min: 0, max: 2147483647, message: '请输入非负整数' }]}
        >
          <InputNumber placeholder="数值越小越靠前" />
        </Form.Item>
        <Form.Item name="enabled" label="启用分类" valuePropName="checked">
          <Switch />
        </Form.Item>
      </div>
    </Dialog>
  )
}

function RemoveCategory({
  row,
  categories,
  close,
  refresh,
}: Edits & { row: Category; categories: Category[] }) {
  const [current, setCurrent] = useState(row)
  const [count, setCount] = useState(row.total)
  const [targets, setTargets] = useState<Models['CategoryName'][]>(
    categories.filter((c) => c.enabled && c.id !== row.id),
  )
  const [form] = Form.useForm<{ target_id: string }>()
  const { message } = App.useApp()
  const disabled = count > 0 && !targets.length
  return (
    <Dialog
      title="删除分类"
      close={close}
      form={form}
      danger
      ok="确认删除"
      disabled={disabled}
      submit={async (v) => {
        const result = await api('delete', '/admin/news-categories/{ident}', {
          params: { ident: row.id },
          query: { expected_version: current.version, target_id: count ? v.target_id : undefined },
        })
        message.success(result.migrated ? '已迁移 ' + result.migrated + ' 篇资讯' : '分类已删除')
        refresh()
      }}
      recover={async (e) => {
        if (e.status === 404) {
          message.warning('分类已删除。')
          close()
        }
        if (e.code === 'stale_version') {
          const { items } = await api('get', '/admin/news-categories', {})
          const latest = items.find((c) => c.id === row.id)
          if (latest) {
            setCurrent(latest)
            setCount(latest.total)
            const available = items.filter((c) => c.enabled && c.id !== row.id)
            setTargets(available)
            if (!available.some((c) => c.id === form.getFieldValue('target_id'))) form.resetFields()
          } else close()
        }
        if (e.code === 'migration_required' || e.code === 'no_enabled_target') {
          setCount(Number(e.info.count))
          setTargets(e.info.targets as Models['CategoryName'][])
          form.resetFields()
        }
        refresh()
      }}
    >
      <p className="help">确认删除「{current.name}」？</p>
      {count > 0 && (
        <>
          <p>需迁移 {count} 篇关联资讯，含已下架稿件。上下架状态将保留。</p>
          {disabled ? (
            <Alert type="warning" title="请先新增或启用其他分类。" />
          ) : (
            <Form.Item name="target_id" label="迁移到" rules={[requiredValue]}>
              <Select
                placeholder="选择其他启用分类"
                options={targets.map((t) => ({ label: t.name, value: t.id }))}
              />
            </Form.Item>
          )}
        </>
      )}
    </Dialog>
  )
}
