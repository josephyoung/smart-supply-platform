import Taro from '@tarojs/taro'
import { Button, Image, View } from '@tarojs/components'
import type { TapProps, SheetProps, PictureProps } from './types'

export const native = true
export function Tap({ id, className = '', label, pressed, disabled, onClick, children }: TapProps) {
  return (
    <Button
      id={id}
      className={'tap ' + className}
      aria-label={label}
      aria-pressed={pressed}
      disabled={disabled}
      onClick={onClick}
    >
      {children}
    </Button>
  )
}
export function Picture({ url, mode, alt, onError }: PictureProps) {
  return (
    <Image className={'picture ' + mode} src={url} mode={mode} aria-label={alt} onError={onError} />
  )
}
export function Sheet({ title, onClose, children }: SheetProps) {
  return (
    <View className="shade" catchMove onClick={onClose}>
      <View className="sheet" onClick={(e) => e.stopPropagation()}>
        <View className="sheetHead">
          <View className="h2">{title}</View>
          <Tap className="round" label="关闭" onClick={onClose}>
            ×
          </Tap>
        </View>
        {children}
      </View>
    </View>
  )
}
export function preview(url: string) {
  void Taro.previewImage({ urls: [url], current: url })
}
export function focusItem(_id: string) {}
export function onResume(_fn: () => void) {
  return () => {}
}

export function ExternalLink({ href, children }: { href: string; children: React.ReactNode }) {
  return (
    <View
      className="rtLink"
      onClick={() =>
        void Taro.showModal({
          title: '外部链接',
          content: href,
          confirmText: '复制链接',
          success: (result) => {
            if (result.confirm) void Taro.setClipboardData({ data: href })
          },
        })
      }
    >
      {children}
    </View>
  )
}
