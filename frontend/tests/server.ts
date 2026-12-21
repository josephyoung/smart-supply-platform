import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { dirname } from 'node:path'
import type { FullConfig } from '@playwright/test'

export default async function setup(config: FullConfig) {
  const python =
    process.env.SUPPLY_PYTHON ||
    (process.platform === 'win32'
      ? '../agent-backend/.venv/Scripts/python.exe'
      : '../agent-backend/.venv/bin/python')
  // 用管道通知退出，等待 Python 完成数据库清理。Windows 也无需向进程组发送信号。
  const child = spawn(python, ['tests/serve.py'], {
    cwd: dirname(config.configFile!),
    stdio: ['pipe', 'pipe', 'inherit'],
  })
  const closed = once(child, 'close')
  async function stop() {
    child.stdin.end()
    const [code, signal] = await closed
    if (code !== 0) throw new Error(`联调站点异常退出（${signal ?? code}），请检查清理日志`)
  }
  const timeout = AbortSignal.timeout(45000)
  try {
    const [ready] = await Promise.race([once(child.stdout, 'data', { signal: timeout }), closed])
    if (String(ready).trim() !== 'ready') throw new Error('联调站点未能启动')
    const response = await fetch(config.projects[0].use.baseURL + '/health/ready', { signal: timeout })
    if (!response.ok) throw new Error(`联调站点未就绪（${response.status}）`)
    return stop
  } catch (error) {
    await stop()
    throw error
  }
}
