import { useState } from 'react'
import { Alert } from 'antd'
import ActionButton from './ActionButton'
import { resumeAccess } from './api'
import { explain } from './errors'

export function SessionWarning() {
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
      title="服务暂不可用，已暂停写入。恢复后请核对最新数据。"
      description={message}
      action={
        <ActionButton onClick={resume} busy={checking}>
          重新检查
        </ActionButton>
      }
    />
  )
}
