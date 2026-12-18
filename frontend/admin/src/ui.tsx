import { useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import {
  Alert,
  Button,
  Empty,
  Form,
  Modal,
  Pagination,
  Spin,
  Table,
  type FormInstance,
  type FormRule,
} from 'antd'
import { ApiError } from '../../shared/http'
import type { Resource } from '../../shared/resource'
import { explain } from './errors'
import { access, listen } from './api'
import ActionButton from './ActionButton'
import { SessionWarning } from './SessionWarning'

export const required: FormRule = { required: true, whitespace: true, message: '请填写此项' }
export const amountRule: FormRule = {
  pattern: /^\d{1,16}(\.\d{1,2})?$/,
  message: '请输入非负金额，最多两位小数',
}
export const requiredValue: FormRule = { required: true, message: '请选择或填写此项' }
export function Status({
  active,
  on = '启用',
  off = '停用',
}: {
  active: boolean
  on?: string
  off?: string
}) {
  return <span className={active ? 'status active' : 'status'}>{active ? on : off}</span>
}
export function Feedback({ result }: { result: Resource<unknown> }) {
  if (result.error)
    return (
      <Alert
        type="error"
        showIcon
        title={explain(result.error)}
        action={<Button onClick={result.reload}>重试</Button>}
      />
    )
  if (!result.data && result.loading)
    return (
      <div className="loading">
        <Spin /> 加载中…
      </div>
    )
  return null
}

type DialogProps<V extends object> = {
  title: ReactNode
  close: () => void
  children: ReactNode
  width?: number
  ok?: string
  danger?: boolean
  disabled?: boolean
  form?: FormInstance<V>
  initial?: Partial<V>
  submit?: (values: V) => Promise<unknown>
  recover?: (error: ApiError) => Promise<void> | void
  extra?: ReactNode
  onChange?: (changes: Partial<V>, values: V) => void
}

export function Dialog<V extends object>({
  title,
  close,
  children,
  width = 620,
  ok = '保存',
  danger = false,
  disabled = false,
  form: external,
  initial,
  submit,
  recover,
  extra,
  onChange,
}: DialogProps<V>) {
  const [form] = Form.useForm<V>(external)
  const paused = useSyncExternalStore(listen, access) !== 'ready'
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const lock = useRef(false)
  const save = async () => {
    if (lock.current || paused || disabled || !submit) return
    lock.current = true
    setBusy(true)
    setError('')
    try {
      const values = await form.validateFields()
      if ((await submit(values)) !== false) close()
    } catch (e) {
      if (e && typeof e === 'object' && 'errorFields' in e) {
        const fields = e.errorFields as { name: string[] }[]
        if (fields[0])
          form.scrollToField(fields[0].name as Parameters<typeof form.scrollToField>[0], {
            focus: true,
            block: 'nearest',
          })
      } else {
        if (access() === 'ready') setError(explain(e))
        if (e instanceof ApiError) {
          if (e.fields.length)
            form.setFields(
              e.fields.map((key) => ({ name: key.split('.'), errors: [explain(e)] })) as Parameters<
                typeof form.setFields
              >[0],
            )
          try {
            await recover?.(e)
          } catch (updateError) {
            setError(explain(e) + ' ' + explain(updateError))
          }
        }
      }
    } finally {
      lock.current = false
      setBusy(false)
    }
  }
  return (
    <Modal
      open
      centered
      transitionName="ant-fade"
      width={width}
      title={title}
      mask={{ closable: false }}
      keyboard={!busy}
      closable={!busy}
      onCancel={() => {
        if (!lock.current) close()
      }}
      className="dialog"
      footer={
        submit ? (
          <div className="dialogActions">
            {extra}
            <Button onClick={close} disabled={busy}>
              取消
            </Button>
            <ActionButton
              type="primary"
              danger={danger}
              onClick={save}
              busy={busy}
              disabled={disabled || paused}
            >
              {ok}
            </ActionButton>
          </div>
        ) : null
      }
    >
      {paused && <SessionWarning />}
      {submit ? (
        <Form
          form={form}
          layout="vertical"
          requiredMark
          initialValues={initial}
          disabled={busy}
          onValuesChange={onChange}
          onFinish={save}
          scrollToFirstError
        >
          {children}
        </Form>
      ) : (
        children
      )}
      {error && <Alert className="formError" type="error" title={error} showIcon />}
    </Modal>
  )
}

type Column<T> = {
  title: ReactNode
  render: (item: T) => ReactNode
  num?: boolean
  width?: number | string
  actions?: boolean
}
const narrow = () => window.matchMedia('(max-width: 760px)')
function subscribe(fn: () => void) {
  const media = narrow()
  media.addEventListener('change', fn)
  return () => media.removeEventListener('change', fn)
}
export function Records<T extends object>({
  rows,
  columns,
  id,
  empty = '暂无记录',
  loading = false,
}: {
  rows: T[]
  columns: Column<T>[]
  id: (row: T) => string | number
  empty?: string
  loading?: boolean
}) {
  const compact = useSyncExternalStore(subscribe, () => narrow().matches)
  const blank = <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={empty} />
  if (compact)
    return (
      <Spin spinning={loading}>
        {rows.length ? (
          <div className="cardList">
            {rows.map((row) => (
              <article className="record" key={id(row)}>
                <div className="recordTitle">{columns[0].render(row)}</div>
                <dl>
                  {columns.slice(1).map(
                    (col, index) =>
                      !col.actions && (
                        <div key={index}>
                          <dt>{col.title}</dt>
                          <dd>{col.render(row)}</dd>
                        </div>
                      ),
                  )}
                </dl>
                {columns.map(
                  (col, index) =>
                    col.actions && (
                      <div key={index} className="recordActions">
                        {col.render(row)}
                      </div>
                    ),
                )}
              </article>
            ))}
          </div>
        ) : (
          blank
        )}
      </Spin>
    )
  return (
    <Table<T>
      rowKey={id}
      dataSource={rows}
      loading={loading}
      pagination={false}
      size="middle"
      locale={{ emptyText: blank }}
      columns={columns.map((col, i) => ({
        key: i,
        title: col.title,
        width: col.width,
        align: col.num || col.actions ? 'right' : 'left',
        className: col.actions ? 'rowActions' : col.num ? 'num' : undefined,
        render: (_, row) => col.render(row),
      }))}
    />
  )
}

export function Pager({
  page,
  total,
  size,
  setPage,
}: {
  page: number
  total: number
  size: number
  setPage: (p: number) => void
}) {
  if (total <= size && page <= 1) return null
  return (
    <div className="pager">
      <Pagination
        current={page}
        total={total}
        pageSize={size}
        showTotal={(n) => '共 ' + n + ' 条'}
        showSizeChanger={false}
        onChange={setPage}
        responsive
      />
    </div>
  )
}
export function LinkButton({
  onClick,
  danger,
  children,
  disabled,
}: {
  onClick: () => void
  danger?: boolean
  disabled?: boolean
  children: ReactNode
}) {
  return (
    <Button type="link" size="small" onClick={onClick} danger={danger} disabled={disabled}>
      {children}
    </Button>
  )
}
