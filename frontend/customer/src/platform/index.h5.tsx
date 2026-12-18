import { useEffect, useRef } from 'react'
import './web.css'
import type { TapProps, SheetProps, PictureProps } from './types'

export const native = false
export function Tap({ id, className = '', label, pressed, disabled, onClick, children }: TapProps) {
  return (
    <button
      type="button"
      id={id}
      className={'tap ' + className}
      aria-label={label}
      aria-pressed={pressed}
      disabled={disabled}
      onClick={onClick}
    >
      {children}
    </button>
  )
}
export function Picture({ url, mode, alt, onError }: PictureProps) {
  return <img className={'picture ' + mode} src={url} alt={alt} onError={onError} />
}
export function Sheet({ title, onClose, children, viewer }: SheetProps) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const modal = ref.current!
    const active = document.activeElement
    const oldOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    if (modal.showModal) modal.showModal()
    else modal.setAttribute('open', '')
    modal.querySelector('button')?.focus()
    return () => {
      modal.close?.()
      document.body.style.overflow = oldOverflow
      if (active instanceof HTMLElement) active.focus({ preventScroll: true })
    }
  }, [])
  return (
    <dialog
      className={'sheet' + (viewer ? ' viewer' : '')}
      ref={ref}
      aria-label={title}
      onCancel={onClose}
      onClick={(event) => {
        const { left, right, top, bottom } = event.currentTarget.getBoundingClientRect()
        if (
          event.target === event.currentTarget &&
          (event.clientX < left ||
            event.clientX > right ||
            event.clientY < top ||
            event.clientY > bottom)
        )
          onClose()
      }}
    >
      <div className="sheetHead">
        <h2>{title}</h2>
        <Tap className="round" label="关闭" onClick={onClose}>
          ×
        </Tap>
      </div>
      {children}
    </dialog>
  )
}
export function focusItem(id: string) {
  requestAnimationFrame(() => document.getElementById(id)?.focus({ preventScroll: true }))
}
export function onResume(fn: () => void) {
  const check = () => {
    if (document.visibilityState === 'visible') fn()
  }
  const show = (e: PageTransitionEvent) => {
    if (e.persisted) fn()
  }
  document.addEventListener('visibilitychange', check)
  window.addEventListener('pageshow', show)
  return () => {
    document.removeEventListener('visibilitychange', check)
    window.removeEventListener('pageshow', show)
  }
}
export function preview(_url: string) {
  // 浏览器使用可关闭的放大对话框。
}

export function ExternalLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <a className="rtLink" href={href} target="_blank" rel="noopener noreferrer">
      {children}
    </a>
  )
}
