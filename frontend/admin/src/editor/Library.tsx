import { mediaUrl } from '../paths'
import { useState } from 'react'
import { Alert, App, Button, Image } from 'antd'
import { sections, beijing } from '../../../shared/format'
import { useResource } from '../../../shared/resource'
import { consoleApi as api, type Models } from '../api'
import { Dialog, Feedback, LinkButton, Pager } from '../ui'
import './editor.css'

type Media = Models['Media']
type Use = { owner: string; title: string; owner_id?: string; draft?: boolean }
const owners: Record<string, string> = { ...sections, news: '资讯', product: '商品' }
type Props = {
  draft?: Models['Draft']
  select: (image: Media) => void
  close: () => void
}
export default function Library({ draft, select, close }: Props) {
  const [page, setPage] = useState(1)
  const [target, setTarget] = useState<Media>()
  const size = 12
  const list = useResource(String(page), (scope) =>
    api('get', '/admin/media', { scope, query: { offset: (page - 1) * size, limit: size } }),
  )
  const { data } = list
  return (
    <Dialog title="图片库" close={close} width={720}>
      <p className="help">上传后即保存，可跨板块复用。同名图片独立存储，取消编辑也会保留。</p>
      <Feedback result={list} />
      {data && (
        <>
          {!data.items.length && <p className="quiet">暂无已上传的图片</p>}
          {data.items.map((item) => (
            <div className="assetRow" key={item.id}>
              <Image src={mediaUrl(item.thumbnail)} alt={item.name} width={62} height={46} />
              <div>
                {item.name}
                <div className="quiet">
                  {beijing(item.created)} · {item.id.slice(0, 8)}
                </div>
              </div>
              <div className="actions">
                <LinkButton
                  onClick={() => {
                    select(item)
                    close()
                  }}
                >
                  {draft ? '插入' : '选用'}
                </LinkButton>
                <LinkButton danger onClick={() => setTarget(item)}>
                  删除
                </LinkButton>
              </div>
            </div>
          ))}
          <Pager page={page} total={data.total} size={size} setPage={setPage} />
        </>
      )}
      {target && (
        <DeleteImage
          media={target}
          draft={draft}
          close={() => setTarget(undefined)}
          done={() => {
            if (page > 1 && data?.items.length === 1) setPage(page - 1)
            else list.reload()
          }}
        />
      )}
    </Dialog>
  )
}

function DeleteImage({
  media,
  draft,
  close,
  done,
}: {
  media: Media
  draft?: Models['Draft']
  close: () => void
  done: () => void
}) {
  const { message } = App.useApp()
  const [blocked, setBlocked] = useState<Use[]>()
  const params = { ident: media.id }
  const uses = useResource(media.id, (scope) =>
    api('get', '/admin/media/{ident}/uses', { params, scope }),
  )
  const rows: Use[] = blocked ?? uses.data?.items ?? []
  const canDelete = !!uses.data && !uses.error && !rows.length
  return (
    <Dialog
      title="删除图片"
      close={close}
      danger
      ok="确认删除"
      disabled={!canDelete}
      submit={async () => {
        await api('delete', '/admin/media/{ident}', { params, body: draft })
        done()
        message.success('图片已删除')
      }}
      recover={(e) => {
        if (e.code === 'media_in_use' && Array.isArray(e.info.uses)) setBlocked(e.info.uses)
        if (e.status === 404) done()
      }}
    >
      <p className="help">
        {media.name} · {media.id}
      </p>
      <Feedback result={uses} />
      {rows.length > 0 && (
        <Alert
          type="warning"
          title="图片仍被引用，请先移除引用并保存。"
          description={rows.map((r, i) => (
            <div key={i}>
              {r.draft ? '当前草稿' : '已保存'} · {owners[r.owner] ?? r.owner} · {r.title}
              {r.owner_id ? ' #' + r.owner_id : ''}
            </div>
          ))}
        />
      )}
      {canDelete && <p>暂无已保存引用。确认删除后无法恢复。{draft && '系统还会检查当前草稿。'}</p>}
      {blocked && <Button onClick={close}>返回图片库</Button>}
    </Dialog>
  )
}
