import { Button, type ButtonProps } from 'antd'

type Props = Omit<ButtonProps, 'loading'> & { busy: boolean }

export default function ActionButton({ busy, disabled, children, ...props }: Props) {
  // 空闲时继承外层 Form 的禁用状态，避免保存中又能触发上传。
  return (
    <Button
      aria-label={typeof children === 'string' ? children : undefined}
      {...props}
      loading={busy}
      aria-busy={busy}
      disabled={busy || disabled || undefined}
    >
      {children}
    </Button>
  )
}
