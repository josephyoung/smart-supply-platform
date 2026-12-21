import { mediaUrl, sitePrefix } from '../paths'
import { useEffect, useRef, useState } from 'react'
import { Alert, Button, Input, Upload } from 'antd'
import type { TextAreaRef } from 'antd/es/input/TextArea'
import { useResource } from '../../../shared/resource'
import ActionButton from '../ActionButton'
import { consoleApi as api, upload, type Models } from '../api'
import { explain } from '../errors'
import { Feedback } from '../ui'
import Library from './Library'
import { insertMedia } from './text'
import './editor.css'

type Draft = Models['Draft']
type FileKind = 'markdown' | 'image'
type Props = {
  section: string
  title: string
  value?: string
  onChange?: (value: string) => void
  setBusy: (value: boolean) => void
  id?: string
}

export function Rendered({ html, cover }: { html: string; cover?: string | null }) {
  return (
    <div
      className="markdown"
      onClick={(event) => {
        const link = (event.target as Element).closest('a')
        if (link) {
          event.preventDefault()
          if (/^https?:\/\//i.test(link.href)) window.open(link.href, '_blank', 'noopener,noreferrer')
        }
      }}
      onErrorCapture={(event) => {
        const target = event.target
        if (target instanceof HTMLImageElement) {
          target.alt = target.alt || '图片不可用'
          target.classList.add('failed')
        }
      }}
    >
      {cover && <img alt="封面" src={mediaUrl(cover)} />}
      {/* html 只取自后端 Markdown 渲染结果，原稿始终作为表单文本。 */}
      <div
        dangerouslySetInnerHTML={{
          __html: sitePrefix
            ? html.replace(/src="\/(?=(assets|media)\/)/g, () => 'src="' + sitePrefix + '/')
            : html,
        }}
      />
    </div>
  )
}

export default function Editor({ value = '', section, title, onChange, setBusy, id }: Props) {
  const textarea = useRef<TextAreaRef>(null)
  const selection = useRef<{ start: number; end: number } | null>(null)
  const alive = useRef(true)
  const lock = useRef(false)
  const [reading, setReading] = useState<FileKind>()
  const busy = reading !== undefined
  const [problem, setProblem] = useState('')
  const [library, setLibrary] = useState(false)
  const lift = section === 'strengths'
  const draft: Draft = { section, title: title?.trim() || '新建草稿', markdown: value }
  const preview = useResource(
    value.trim() ? section + '\n' + value : null,
    (scope) =>
      api('post', '/admin/markdown/preview', { scope, body: { markdown: value, lift_cover: lift } }),
    240,
  )

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  function remember() {
    const input = textarea.current?.resizableTextArea?.textArea
    if (input) selection.current = { start: input.selectionStart, end: input.selectionEnd }
  }
  function insert(ref: string, at = selection.current) {
    const { markdown, cursor } = insertMedia(value, at, ref)
    onChange?.(markdown)
    selection.current = { start: cursor, end: cursor }
    requestAnimationFrame(() => {
      const input = textarea.current?.resizableTextArea?.textArea
      if (!input) return
      input.focus()
      input.setSelectionRange(cursor, cursor)
    })
  }
  async function read(file: File, kind: FileKind) {
    if (lock.current) return
    if (document.activeElement === textarea.current?.resizableTextArea?.textArea) remember()
    const at = selection.current
    lock.current = true
    setReading(kind)
    setBusy(true)
    setProblem('')
    try {
      if (kind === 'image') {
        const image = await upload('/admin/media', file)
        if (alive.current) insert(image.markdown, at)
      } else {
        const source = await upload('/admin/markdown/import', file)
        if (alive.current) {
          selection.current = null
          onChange?.(source.markdown)
        }
      }
    } catch (e) {
      if (alive.current) setProblem(explain(e))
    } finally {
      lock.current = false
      if (alive.current) {
        setReading(undefined)
        setBusy(false)
      }
    }
  }
  return (
    <div className="stack">
      <div className="tools">
        <Upload
          showUploadList={false}
          accept=".md,.markdown"
          disabled={busy || undefined}
          beforeUpload={(file) => {
            void read(file, 'markdown')
            return Upload.LIST_IGNORE
          }}
        >
          <ActionButton busy={reading === 'markdown'} disabled={busy}>
            导入 Markdown
          </ActionButton>
        </Upload>
        <Upload
          showUploadList={false}
          accept="image/png,image/jpeg,image/webp,image/gif"
          disabled={busy || undefined}
          beforeUpload={(file) => {
            void read(file, 'image')
            return Upload.LIST_IGNORE
          }}
        >
          <ActionButton busy={reading === 'image'} disabled={busy}>
            上传图片
          </ActionButton>
        </Upload>
        <Button disabled={busy || undefined} onClick={() => setLibrary(true)}>
          图片库
        </Button>
        <span className="quiet">{busy ? '正在处理文件…' : '图片最大 8 MiB，导入会替换原文'}</span>
      </div>
      {problem && <Alert type="error" title={problem} />}
      <div className="editorSplit">
        <div className="editorPane">
          <b>Markdown 原文</b>
          <Input.TextArea
            id={id}
            aria-label="Markdown 原文"
            value={value}
            onChange={(e) => onChange?.(e.target.value)}
            onSelect={remember}
            onBlur={remember}
            ref={textarea}
            readOnly={busy}
            className="editorInput"
          />
        </div>
        <div className="editorPane">
          <b>预览</b>
          <div className="preview" aria-live="polite">
            <Feedback result={preview} />
            {!value.trim() && <p className="quiet">输入或导入 Markdown 后预览</p>}
            {preview.data && (
              <Rendered html={preview.data.html} cover={lift ? preview.data.images[0] : null} />
            )}
          </div>
        </div>
      </div>
      {library && (
        <Library
          draft={draft}
          select={(image) => insert(image.markdown)}
          close={() => setLibrary(false)}
        />
      )}
    </div>
  )
}
