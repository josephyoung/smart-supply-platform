import { useState } from 'react'
import { Alert, App, Button, Form, Input, InputNumber, Select } from 'antd'
import { consoleApi as api, type Models } from '../api'
import { Dialog, LinkButton, Records, required, requiredValue } from '../ui'

type Source = Models['Source-Output']
type Fields = Models['Source-Input']
const types: Record<string, string> = { search: '搜索', page: '网页', rss: 'RSS' }
type Props = { rows: Source[]; refresh: () => void }

export default function Sources({ rows, refresh }: Props) {
  const [edit, setEdit] = useState<Source | 'new'>()
  const [remove, setRemove] = useState<Source>()
  const { message } = App.useApp()
  return (
    <>
      <div className="toolbar">
        <h2>资讯来源</h2>
        <Button type="primary" onClick={() => setEdit('new')}>
          新增来源
        </Button>
      </div>
      <Records
        id={(r) => r.id}
        rows={rows}
        empty="请新增搜索、网页或 RSS 来源"
        columns={[
          {
            title: '来源',
            render: (r) => (
              <>
                <b>{r.name}</b>
                <p className="quiet">{types[r.kind]}</p>
              </>
            ),
          },
          {
            title: '网址与采集要求',
            render: (r) => (
              <>
                <div>{r.url}</div>
                <div className="pre">{r.instruction || '暂无指令'}</div>
              </>
            ),
            width: '36%',
          },
          { title: '回溯', render: (r) => r.backfill_days + ' 天' },
          {
            title: '操作',
            actions: true,
            render: (r) => (
              <div className="actions">
                <LinkButton onClick={() => setEdit(r)}>编辑</LinkButton>
                <LinkButton danger onClick={() => setRemove(r)}>
                  删除
                </LinkButton>
              </div>
            ),
          },
        ]}
      />
      {edit && (
        <SourceForm
          initial={edit === 'new' ? undefined : edit}
          close={() => setEdit(undefined)}
          refresh={refresh}
        />
      )}
      {remove && (
        <Dialog
          title="删除资讯来源"
          close={() => setRemove(undefined)}
          ok="确认删除"
          danger
          submit={async () => {
            await api('delete', '/admin/news-sources/{ident}', {
              params: { ident: remove.id },
              query: { expected_version: remove.version },
            })
            message.success('来源已删除')
            refresh()
          }}
          recover={(e) => {
            refresh()
            if (e.status === 404 || e.code === 'stale_version') {
              setRemove(undefined)
              message.warning('来源已变更，请核对列表后重新选择。')
            }
          }}
        >
          <p>确认删除「{remove.name}」？已入库的资讯会保留。</p>
        </Dialog>
      )}
    </>
  )
}

function SourceForm({
  initial,
  close,
  refresh,
}: {
  initial?: Source
  close: () => void
  refresh: () => void
}) {
  const [base, set] = useState(initial)
  const [form] = Form.useForm<Fields>()
  const kind = Form.useWatch('kind', form) ?? initial?.kind ?? 'search'
  const { message } = App.useApp()
  return (
    <Dialog<Fields>
      form={form}
      close={close}
      title={base ? '编辑来源' : '新增来源'}
      initial={
        initial
          ? { ...initial, kind: initial.kind as Fields['kind'] }
          : { kind: 'search', backfill_days: 30 }
      }
      submit={async (v) => {
        const body = {
          name: v.name.trim(),
          kind: v.kind,
          url: v.kind === 'search' ? null : v.url?.trim(),
          instruction: v.instruction?.trim() ?? '',
          backfill_days: v.backfill_days,
        }
        if (base && initial) {
          const patch = Object.fromEntries(
            Object.entries(body).filter(([key, value]) => initial[key as keyof typeof body] !== value),
          )
          if (!Object.keys(patch).length) throw new Error('尚未修改来源资料')
          await api('patch', '/admin/news-sources/{ident}', {
            params: { ident: base.id },
            body: { ...patch, expected_version: base.version },
          })
        } else await api('post', '/admin/news-sources', { body: { ...body, enabled: false } })
        message.success('来源已保存')
        refresh()
      }}
      recover={async (e) => {
        refresh()
        if (base && e.code === 'stale_version') {
          const list = await api('get', '/admin/news-sources', {})
          const latest = list.items.find((row) => row.id === base.id)
          if (latest) set(latest)
        }
      }}
    >
      <p className="help">
        {base
          ? '保存变更会取消相关未结束任务，已启用来源可能在下一轮扫描执行。'
          : '新增来源默认停用，请到采集中心启用。'}
      </p>
      {base && base !== initial && (
        <Alert
          type="warning"
          title={`最新版本 v${base.version} · ${base.name} · ${types[base.kind]}`}
          description={'回溯 ' + base.backfill_days + ' 天 · ' + (base.instruction || base.url || '')}
        />
      )}
      <div className="formGrid">
        <Form.Item name="name" label="来源名称" rules={[required]}>
          <Input maxLength={300} autoFocus />
        </Form.Item>
        <Form.Item name="kind" label="来源类型" rules={[requiredValue]}>
          <Select options={Object.entries(types).map(([value, label]) => ({ value, label }))} />
        </Form.Item>
      </div>
      {kind !== 'search' && (
        <Form.Item
          name="url"
          label={kind === 'rss' ? 'RSS 地址' : '网页地址'}
          rules={[
            required,
            { type: 'url', message: '请填写有效网址' },
            { pattern: /^https:\/\//, message: '网址必须以 https:// 开头' },
          ]}
        >
          <Input placeholder="https://" />
        </Form.Item>
      )}
      <Form.Item name="instruction" label="采集要求" rules={kind === 'search' ? [required] : []}>
        <Input.TextArea rows={4} maxLength={3000} placeholder="只填写可公开检索的信息" />
      </Form.Item>
      <div className="formGrid">
        <Form.Item
          name="backfill_days"
          label="首次回溯（天）"
          rules={[requiredValue, { type: 'integer', min: 1, max: 3650 }]}
        >
          <InputNumber min={1} max={3650} />
        </Form.Item>
      </div>
    </Dialog>
  )
}
