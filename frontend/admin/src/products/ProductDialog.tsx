import { useState } from 'react'
import { Alert, App, Button, Form, Input, InputNumber, Upload } from 'antd'
import { MinusCircleOutlined, PlusOutlined } from '@ant-design/icons'
import { amount, money } from '../../../shared/format'
import { useResource } from '../../../shared/resource'
import ActionButton from '../ActionButton'
import { consoleApi as api, upload, type Models } from '../api'
import { explain } from '../errors'
import { amountRule, Dialog, Feedback, required } from '../ui'
import Library from '../editor/Library'

type Product = Models['OwnerProduct']
export type Mode = 'edit' | 'daily' | 'retail' | 'active'
type Props = {
  mode: Mode
  sku?: string
  day?: string
  close: () => void
  saved: (item: Product) => void
  refresh: () => void
}
type Fields = Omit<Product, 'specs'> & { specs: { name: string; value: string }[] }

// 仅补交打开弹窗后本人修改的字段，冲突重读只更新并发版本。
function changes<T extends Partial<Product>>(original: Product, draft: T, version: number) {
  const patch: Partial<T> = { ...draft }
  for (const key of Object.keys(draft) as (keyof T & keyof Product)[]) {
    if (JSON.stringify(original[key]) === JSON.stringify(draft[key])) delete patch[key]
  }
  if (!Object.keys(patch).length) throw new Error('尚未修改商品或报价。')
  return { ...patch, expected_version: version }
}

export default function ProductDialog(props: Props) {
  const { sku, close } = props
  const result = useResource(sku ?? null, (scope) =>
    api('get', '/admin/products/{sku}', { params: { sku: sku! }, scope }),
  )
  if (sku && !result.data)
    return (
      <Dialog
        title="商品与报价"
        close={() => {
          if (result.error) props.refresh()
          close()
        }}
      >
        <Feedback result={result} />
      </Dialog>
    )
  return <Editor {...props} initial={result.data} />
}

function Editor({ mode, sku, initial, day, close, saved, refresh }: Props & { initial?: Product }) {
  const [form] = Form.useForm<Fields>()
  const { message } = App.useApp()
  const [base, setBase] = useState(initial)
  const [openedOn] = useState(day)
  const [uploading, setUploading] = useState(false)
  const [library, setLibrary] = useState(false)
  const [invalid, setInvalid] = useState(false)
  const [withdraw, setWithdraw] = useState(false)
  const [imageError, setImageError] = useState('')
  const creating = mode === 'edit' && !initial
  const activeLabel = initial?.active ? '停用' : '启用'
  const alreadyChanged = mode === 'active' && base?.active !== initial?.active
  const title = {
    edit: sku ? '编辑型号' : '新增型号',
    daily: '底价与库存',
    retail: '对客报价',
    active: activeLabel + '型号',
  }[mode]
  const nextDay = !!(day && openedOn && day !== openedOn)
  const version = base?.version ?? 0
  async function submit(v: Fields) {
    if (mode !== 'active' && openedOn) {
      const { day: actual } = await api('get', '/admin/products', { query: { limit: 1 } })
      if (actual !== openedOn) {
        refresh()
        throw new Error('业务日已变更，请重新打开后核对今日报价。')
      }
    }
    if (mode === 'active' && base)
      return api('patch', '/admin/products/{sku}', {
        params: { sku: base.sku },
        body: { active: !base.active, expected_version: version },
      })
    if (mode === 'retail' && base)
      return api('put', '/admin/products/{sku}/platform-price', {
        params: { sku: base.sku },
        body: {
          platform_price_cny: withdraw ? null : amount(v.platform_price_cny ?? ''),
          expected_version: version,
        },
      })
    const quote = {
      domestic: v.domestic ?? null,
      overseas: v.overseas ?? null,
      domestic_location: v.domestic_location?.trim() || null,
      overseas_location: v.overseas_location?.trim() || null,
      ...(v.owner_floor_cny ? { owner_floor_cny: amount(v.owner_floor_cny) } : {}),
    }
    if (mode === 'daily' && initial)
      return api('put', '/admin/products/{sku}/daily-quote', {
        params: { sku: initial.sku },
        body: changes(initial, quote, version),
      })
    const specs = Object.fromEntries((v.specs || []).map((s) => [s.name.trim(), s.value.trim()]))
    if (Object.keys(specs).length !== v.specs?.length && v.specs?.length)
      throw new Error('规格名称不能重复')
    const product = {
      ...quote,
      name: v.name.trim(),
      series: v.series.trim(),
      unit: v.unit.trim(),
      intro: v.intro?.trim() ?? '',
      specs,
      image: v.image?.trim() || null,
    }
    return initial
      ? api('patch', '/admin/products/{sku}', {
          params: { sku: initial.sku },
          body: changes(initial, product, version),
        })
      : api('post', '/admin/products', {
          body: {
            ...product,
            active: true,
            ...(v.platform_price_cny ? { platform_price_cny: amount(v.platform_price_cny) } : {}),
          },
        })
  }

  return (
    <Dialog<Fields>
      form={form}
      width={mode === 'edit' ? 760 : 570}
      title={title + (base ? ' · ' + base.name : '')}
      close={close}
      initial={{
        unit: '台',
        ...initial,
        specs: Object.entries(initial?.specs ?? {}).map(([name, value]) => ({ name, value })),
      }}
      disabled={uploading || invalid || nextDay || alreadyChanged}
      ok={mode === 'active' ? activeLabel : withdraw ? '确认撤销' : '保存'}
      danger={(mode === 'active' && base?.active) || withdraw}
      submit={async (v) => {
        const result = await submit(v)
        message.success(title + '成功')
        saved(result)
      }}
      recover={async (e) => {
        if (e.status === 404) {
          setInvalid(true)
          refresh()
        }
        if (e.code === 'stale_version' && sku) {
          setBase(await api('get', '/admin/products/{sku}', { params: { sku } }))
          refresh()
        }
      }}
    >
      {nextDay && <Alert type="warning" title="业务日已变更，请重新打开后核对今日报价。" />}
      {base && base !== initial && (
        <Alert
          type="warning"
          title={`最新版本 v${base.version} · ${base.name}（${base.active ? '启用' : '停用'}）`}
          description={`底价 ${money(base.owner_floor_cny)}，对客价 ${money(base.platform_price_cny)}，国内仓 ${base.domestic ?? '暂无'}，海外仓 ${base.overseas ?? '暂无'}`}
        />
      )}
      {base && base !== initial && (mode === 'edit' || mode === 'daily') && (
        <details>
          <summary>查看最新商品资料</summary>
          <p>
            仓库地点 · {base.domestic_location || '暂无'} / {base.overseas_location || '暂无'}
          </p>
          {mode === 'edit' && (
            <>
              <p>
                {base.series} · 按{base.unit}计价 · {base.image || '无图片'}
              </p>
              <p>{base.intro}</p>
              {Object.entries(base.specs).map(([name, value]) => (
                <p key={name}>
                  {name}　{value}
                </p>
              ))}
            </>
          )}
        </details>
      )}
      {mode === 'active' && (
        <p>
          {alreadyChanged
            ? '该操作已由其他管理员完成，请关闭弹窗。'
            : base?.active
              ? '停用后该型号将从客户行情和采集目录移除，原有报价保留。'
              : '启用后客户可查看该型号。'}
        </p>
      )}
      {mode === 'edit' && (
        <>
          <div className="formGrid productIdentity">
            <Form.Item
              name="name"
              label="型号"
              rules={[required, { pattern: /^[^,]+$/, message: '型号不能含英文逗号' }]}
            >
              <Input maxLength={300} autoFocus />
            </Form.Item>
            <Form.Item name="series" label="系列" rules={[required]}>
              <Input maxLength={300} />
            </Form.Item>
            <Form.Item name="unit" label="计价单位" rules={[required]}>
              <Input maxLength={300} />
            </Form.Item>
            <Form.Item name="intro" label="简介" className="full">
              <Input.TextArea rows={2} />
            </Form.Item>
          </div>
          <Form.List name="specs">
            {(fields, { add, remove }) => (
              <div className="specs">
                <div className="spread">
                  <h3>规格</h3>
                  <Button type="link" icon={<PlusOutlined />} onClick={() => add()}>
                    添加规格
                  </Button>
                </div>
                {fields.map(({ key, name }) => (
                  <div className="specLine" key={key}>
                    <Form.Item name={[name, 'name']} rules={[required]}>
                      <Input aria-label="规格名称" placeholder="规格名称" />
                    </Form.Item>
                    <Form.Item name={[name, 'value']} rules={[required]}>
                      <Input aria-label="规格值" placeholder="规格值" />
                    </Form.Item>
                    <Button
                      type="text"
                      aria-label="移除规格"
                      icon={<MinusCircleOutlined />}
                      onClick={() => remove(name)}
                    />
                  </div>
                ))}
              </div>
            )}
          </Form.List>
          <div className="imageEditor">
            <Form.Item
              name="image"
              label="产品图片"
              rules={[
                {
                  pattern: /^\/(?:media\/[\w-]+|assets\/[\w.-]+\.webp)$/,
                  message: '请使用已保存图片的地址',
                },
              ]}
            >
              <Input allowClear placeholder="/assets/ 或 /media/ 图片地址" />
            </Form.Item>
            <Upload
              accept="image/png,image/jpeg,image/webp,image/gif"
              showUploadList={false}
              disabled={uploading || undefined}
              beforeUpload={(file) => {
                setUploading(true)
                setImageError('')
                void upload('/admin/media', file)
                  .then((media) => form.setFieldValue('image', media.url))
                  .catch((e) => setImageError(explain(e)))
                  .finally(() => setUploading(false))
                return Upload.LIST_IGNORE
              }}
            >
              <ActionButton busy={uploading}>上传图片</ActionButton>
            </Upload>
            <Button onClick={() => setLibrary(true)} disabled={uploading || undefined}>
              图片库
            </Button>
          </div>
          {library && (
            <Library
              close={() => setLibrary(false)}
              select={(file) => form.setFieldValue('image', file.url)}
            />
          )}
          {imageError && <p className="danger">{imageError}</p>}
        </>
      )}
      {(mode === 'daily' || mode === 'edit') && (
        <>
          <p className="help">
            业务日 {openedOn}　底价仅管理端可见。
            {creating && '对客价直接展示给客户，留空显示“暂无平台报价”。'}
          </p>
          <div className="formGrid">
            <Form.Item
              className={creating ? undefined : 'full'}
              name="owner_floor_cny"
              label="今日底价（CNY）"
              rules={initial?.owner_floor_cny != null ? [required, amountRule] : [amountRule]}
            >
              <Input inputMode="decimal" placeholder="未录入" />
            </Form.Item>
            {creating && (
              <Form.Item name="platform_price_cny" label="对客价（CNY）" rules={[amountRule]}>
                <Input inputMode="decimal" placeholder="选填，可稍后报价" />
              </Form.Item>
            )}
            <p className="full help">库存留空表示未知，填 0 表示无货。</p>
            {(['domestic', 'overseas'] as const).map((key, i) => {
              const label = i === 0 ? '国内仓' : '海外仓'
              return (
                <div key={key}>
                  <Form.Item
                    name={key}
                    label={label + '库存'}
                    rules={[{ type: 'integer', min: 0, max: 2147483647, message: '请填写非负整数' }]}
                  >
                    <InputNumber controls={false} placeholder="暂无" inputMode="numeric" />
                  </Form.Item>
                  <Form.Item name={key + '_location'} label={label + '地点'}>
                    <Input maxLength={300} />
                  </Form.Item>
                </div>
              )
            })}
          </div>
        </>
      )}
      {mode === 'retail' && (
        <>
          <p className="help">业务日 {openedOn}　此报价直接展示给客户，独立于货主底价。</p>
          <Form.Item
            name="platform_price_cny"
            label="对客价（CNY）"
            rules={withdraw ? [] : [required, amountRule]}
          >
            <Input inputMode="decimal" disabled={withdraw || undefined} autoFocus />
          </Form.Item>
          {base?.platform_price_cny != null && (
            <div className="tools">
              <Button danger={!withdraw} onClick={() => setWithdraw(!withdraw)}>
                {withdraw ? '继续录入' : '撤销报价'}
              </Button>
              {withdraw && <span className="danger">确认后客户将看到“暂无平台报价”。</span>}
            </div>
          )}
        </>
      )}
    </Dialog>
  )
}
