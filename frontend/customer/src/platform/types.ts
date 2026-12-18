import type { ReactNode } from 'react'

export interface TapProps {
  id?: string
  className?: string
  label?: string
  pressed?: boolean
  disabled?: boolean
  onClick: () => void
  children: ReactNode
}
export interface SheetProps {
  children: ReactNode
  title: string
  onClose: () => void
  viewer?: boolean
}
export interface PictureProps {
  url: string
  alt: string
  mode: 'aspectFit' | 'aspectFill' | 'widthFix'
  onError?: () => void
}
