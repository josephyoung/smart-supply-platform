import { useState, useSyncExternalStore } from 'react'
import { Alert } from 'antd'
import ActionButton from './ActionButton'
import { access, listen, resumeAccess } from './api'
import { explain } from './errors'

export function SessionWarning() {
  const session = useSyncExternalStore(listen, access)
  const [checking, setChecking] = useState(false)
  const [message, setMessage] = useState('')
  async function resume() {
    setChecking(true)
    try {
      await resumeAccess()
    } catch (e) {
      setMessage(explain(e))
    } finally {
      setChecking(false)
    }
  }
  return (
    <Alert
      showIcon
      type="error"
      className="pause"
      title={
        session === 'expired'
          ? '管理会话已失效，已停止管理请求。请在网关重新登录后恢复会话。'
          : '服务暂不可用，已暂停写入。恢复后请核对最新数据。'
      }
      description={message}
      action={
        <ActionButton onClick={resume} busy={checking}>
          {session === 'expired' ? '恢复会话' : '重新检查'}
        </ActionButton>
      }
    />
  )
}
