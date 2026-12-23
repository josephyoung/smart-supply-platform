import { useRef, useState } from 'react'
import { Alert, App, Form, Input, Select, Tag } from 'antd'
import { beijing, publicationText } from '../../../shared/format'
import { ApiError } from '../../../shared/http'
import { useResource } from '../../../shared/resource'
import { consoleApi as api, type Models } from '../api'
import Editor, { Rendered } from '../editor/Editor'
import { mergeTags } from '../editor/text'
import { Dialog, Feedback, Status, required } from '../ui'
import type { Category } from './Categories'

type Article = Models['Editor']
export type Detail = { id: number } & (
  { mode: 'view' | 'edit' } | { mode: 'visibility'; visible: boolean }
)
type Props = { close: () => void; refresh: () => void; categories: Category[] }
export default function ArticleDialog(props: Props & Detail) {
  const { id, mode, close, refresh } = props
  const result = useResource(String(id), (scope) =>
    api('get', '/admin/news/{ident}', { scope, params: { ident: id } }),
  )
  const article = result.data
  const { message } = App.useApp()
  if (!article)
    return (
      <Dialog
        title="资讯详情"
        close={() => {
          close()
          if (result.error) refresh()
        }}
      >
        <Feedback result={result} />
      </Dialog>
    )
  if (mode === 'view')
    return (
      <Dialog title={article.title} close={close} width={800}>
        <div className="stack">
          <div className="tools quiet">
            <Status active={article.visible} on="展示中" off="已下架" />
            <span>{article.category_name}</span>
            {article.url ? (
              <a href={article.url} target="_blank" rel="noopener noreferrer">
                {article.source_name}
              </a>
            ) : (
              <span>{article.source_name}</span>
            )}
            <span>
              发布时间 {publicationText(article)} {article.publication_note}
            </span>
          </div>
          <div className="tools">
            {article.tags.map((tag) => (
              <Tag key={tag}>{tag}</Tag>
            ))}
          </div>
          <Rendered html={article.html} />
        </div>
      </Dialog>
    )
  if (props.mode === 'visibility') {
    const { visible } = props
    const label = visible ? '上架' : '下架'
    const finished = article.visible === visible
    return (
      <Dialog
        title={label + '资讯'}
        close={close}
        ok={'确认' + label}
        disabled={finished || result.loading || !!result.error}
        danger={!visible}
        submit={async () => {
          await api('put', '/admin/news/{ident}/visibility', {
            params: { ident: id },
            body: { expected_version: article.version, visible },
          })
          message.success('已' + label)
          refresh()
        }}
        recover={() => {
          refresh()
          result.reload()
        }}
      >
        <Feedback result={result} />
        {finished ? (
          <p>
            「{article.title}」已由其他管理员{label}，请关闭弹窗。
          </p>
        ) : (
          <p>
            确认{label}「{article.title}」？
            {visible ? '上架后客户可在资讯列表查看。' : '下架后客户将无法访问该稿件。'}
          </p>
        )}
      </Dialog>
    )
  }
  return <ArticleForm article={article} {...props} />
}

type Fields = {
  title: string
  category_id: string
  markdown: string
  source_name: string
  url?: string
  precision: string
  published_on: string
  published_at: string
}
type FormProps = Props & {
  article?: Article
  initialCategory?: string
  onCreated?: (item: Article) => void
}
export function ArticleForm({
  article,
  close,
  refresh,
  categories,
  initialCategory,
  onCreated,
}: FormProps) {
  const [base, set] = useState(article)
  const [form] = Form.useForm<Fields>()
  const title = Form.useWatch('title', form)
  const [tags, setTags] = useState(article?.tags ?? [])
  // 整个新增窗口复用条目标识，仅在原样重试时认领响应丢失的保存结果。
  const [draftId] = useState(() => (article ? undefined : crypto.randomUUID()))
  const unconfirmed = useRef<string>()
  const precision = article?.published_on ? 'date' : article && !article.published_at ? 'none' : 'time'
  const mode = Form.useWatch('precision', form) ?? precision
  const [publishedAt] = useState(() =>
    beijing(article?.published_at || new Date().toISOString()).replace(' ', 'T'),
  )
  const [pending, setPending] = useState('')
  const [busy, setBusy] = useState(false)
  const [gone, setGone] = useState(false)
  const composing = useRef(false)
  const { message } = App.useApp()
  function commitTags(raw: string) {
    setTags((old) => mergeTags(old, raw))
    setPending('')
  }
  const categoryOptions = [
    { value: 'unclassified', label: '待分类' },
    ...categories
      .filter((r) => r.enabled || r.id === base?.category_id)
      .map((c) => ({
        value: c.id,
        label: c.name + (c.enabled ? '' : '（已停用）'),
        disabled: !c.enabled,
      })),
  ]
  return (
    <Dialog<Fields>
      form={form}
      title={article ? '编辑资讯' : '新增资讯'}
      close={close}
      width={1060}
      disabled={busy || gone}
      initial={{
        title: article?.title ?? '',
        category_id: article?.category_id ?? initialCategory ?? 'unclassified',
        markdown: article?.original_markdown ?? '',
        source_name: '本站',
        precision,
        published_on: article?.published_on ?? publishedAt.slice(0, 10),
        published_at: publishedAt,
      }}
      submit={async (v) => {
        const unchanged =
          article &&
          v.precision === precision &&
          (precision === 'none' ||
            (precision === 'date'
              ? v.published_on === article.published_on
              : v.published_at === publishedAt))
        const publication = unchanged
          ? {}
          : v.precision === 'date'
            ? { published_on: v.published_on }
            : v.precision === 'time'
              ? { published_at: v.published_at + '+08:00' }
              : article
                ? { published_at: null, published_on: null }
                : {}
        const content = {
          ...publication,
          title: v.title.trim(),
          category_id: v.category_id === 'unclassified' ? null : v.category_id,
          tags: mergeTags(tags, pending),
          markdown: v.markdown,
        }
        if (base) {
          await api('patch', '/admin/news/{ident}', {
            params: { ident: base.id },
            body: { ...content, expected_version: base.version },
          })
          message.success('资讯已保存')
        } else {
          const body = {
            ...content,
            source_id: 'manual',
            external_id: draftId,
            source_name: v.source_name.trim(),
            url: v.url?.trim() || null,

            visible: false,
          }
          const created = await api('post', '/admin/news', { body }).catch((error) => {
            if (
              error instanceof ApiError &&
              (error.status === 0 || error.status >= 500 || error.code === 'invalid_response')
            )
              unconfirmed.current ??= JSON.stringify(body)
            throw error
          })
          const recovered =
            created.external_id === draftId &&
            created.source_id === 'manual' &&
            created.version === 1 &&
            unconfirmed.current !== undefined &&
            unconfirmed.current === JSON.stringify(body)
          if (!created.added && !recovered) {
            refresh()
            throw new Error(
              '该资讯已存在，未覆盖「' + created.title + '」。请核对原文链接或从列表编辑已有稿件。',
            )
          }
          message.success('资讯已保存，上架后客户可见')
          onCreated?.(created)
        }
        refresh()
      }}
      recover={async (e) => {
        if (e.status === 404) setGone(true)
        if (e.status === 409 || e.status === 404) refresh()
        if (article && e.code === 'stale_version')
          set(await api('get', '/admin/news/{ident}', { params: { ident: article.id } }))
      }}
    >
      {base && base !== article && (
        <Alert
          type="warning"
          title={'最新版本 v' + base.version + ' · ' + base.title}
          description={
            <details>
              <summary>对照服务器原稿</summary>
              <p>
                {base.category_name} · {base.tags.join('、')}
              </p>
              <pre className="pre">{base.original_markdown}</pre>
            </details>
          }
        />
      )}
      <div className={article ? undefined : 'articleHeadline'}>
        <Form.Item name="title" label="标题" rules={[required]}>
          <Input maxLength={300} placeholder="输入资讯标题" autoFocus />
        </Form.Item>
        <Form.Item name="precision" label="时间精度">
          <Select
            options={[
              { value: 'date', label: '仅日期' },
              { value: 'time', label: '精确时刻' },
              { value: 'none', label: '未注明' },
            ]}
          />
        </Form.Item>
        {mode === 'date' && (
          <Form.Item name="published_on" label="发布日期" rules={[required]}>
            <Input type="date" />
          </Form.Item>
        )}
        {mode === 'time' && (
          <Form.Item name="published_at" label="发布时间（北京）" rules={[required]}>
            <Input type="datetime-local" />
          </Form.Item>
        )}
      </div>
      {!article && (
        <div className="newsMeta">
          <Form.Item name="source_name" label="来源名称" rules={[required]}>
            <Input maxLength={300} />
          </Form.Item>
          <Form.Item
            name="url"
            label="原文链接"
            rules={[
              {
                pattern: /^https?:\/\/\S+$/i,
                message: '请填写以 http:// 或 https:// 开头的原文链接',
              },
            ]}
          >
            <Input allowClear maxLength={2083} placeholder="选填，原创资讯可留空" />
          </Form.Item>
        </div>
      )}
      <div className="newsMeta">
        <Form.Item name="category_id" label="主分类">
          <Select options={categoryOptions} />
        </Form.Item>
        <Form.Item label="标签" htmlFor="tag-input">
          <div className="tagInput">
            {tags.map((tag) => (
              <Tag closable key={tag} onClose={() => setTags(tags.filter((t) => t !== tag))}>
                {tag}
              </Tag>
            ))}
            <Input
              id="tag-input"
              variant="borderless"
              placeholder="输入标签后按回车"
              value={pending}
              onCompositionStart={() => {
                composing.current = true
              }}
              onCompositionEnd={(e) => {
                composing.current = false
                setPending(e.currentTarget.value)
              }}
              onPressEnter={(e) => {
                e.preventDefault()
                if (!composing.current) commitTags(pending)
              }}
              onChange={(e) => {
                const raw = e.target.value
                if (!composing.current && /[,，、]/.test(raw)) commitTags(raw)
                else setPending(raw)
              }}
            />
          </div>
        </Form.Item>
      </div>
      <p className="help">
        {!article && '保存后默认下架，确认上架后客户可见。'}用“## 摘要”和“##
        正文”分段。正文需含文字和至少一张已保存的图片。
      </p>
      <Form.Item name="markdown" rules={[required]}>
        <Editor section="news" title={title ?? article?.title ?? ''} setBusy={setBusy} />
      </Form.Item>
    </Dialog>
  )
}
