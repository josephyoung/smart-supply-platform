import { apiPrefix } from './paths'
import { createContext, useContext, useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Input, Result, Spin } from 'antd'
import { LockOutlined, LogoutOutlined, UserOutlined } from '@ant-design/icons'
import ActionButton from './ActionButton'
import './login.css'

async function session(
  method: 'GET' | 'POST' | 'DELETE',
  credentials?: { username: string; password: string },
) {
  const response = await fetch(apiPrefix + '/session', {
    method,
    credentials: 'same-origin',
    cache: 'no-store',
    redirect: 'error',
    signal: AbortSignal.timeout(15000),
    headers: {
      'X-Requested-With': 'SupplyConsole',
      ...(credentials && { 'Content-Type': 'application/json' }),
    },
    body: JSON.stringify(credentials),
  })
  return response
}

const Account = createContext('')

export function AccountMenu() {
  const username = useContext(Account)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  async function logout() {
    setBusy(true)
    const status = await session('DELETE')
      .then((res) => res.status)
      .catch(() => 0)
    if (status === 204 || status === 401) return window.location.reload()
    setError(true)
    setBusy(false)
  }
  return (
    <div className="accountMenu">
      <div className="accountName">
        <UserOutlined />
        <span title={username}>{username}</span>
      </div>
      {error && <span role="alert">退出失败，请重试</span>}
      <ActionButton icon={<LogoutOutlined />} type="text" busy={busy} onClick={logout}>
        退出登录
      </ActionButton>
    </div>
  )
}

export function SessionGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<'checking' | { username: string } | 'login' | 'error'>('checking')
  useEffect(() => {
    if (state !== 'checking') return
    session('GET')
      .then(async (response) => {
        if (response.status === 401) return setState('login')
        if (!response.ok) return setState('error')
        const { username } = await response.json()
        setState(typeof username === 'string' && username ? { username } : 'error')
      })
      .catch(() => setState('error'))
  }, [state])
  if (typeof state === 'object')
    return <Account.Provider value={state.username}>{children}</Account.Provider>
  if (state === 'login') return <Login />
  if (state === 'error')
    return (
      <Result
        status="warning"
        title="无法检查登录状态"
        subTitle="请检查网络和登录服务配置。"
        extra={
          <ActionButton busy={false} onClick={() => setState('checking')}>
            重试
          </ActionButton>
        }
      />
    )
  return (
    <div className="loading">
      <Spin /> 正在检查登录状态…
    </div>
  )
}

export function Login({ expired = false }: { expired?: boolean }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(expired ? '登录已过期，请重新登录' : '')
  useEffect(() => {
    document.title = '管理后台登录 · 智能供应链平台'
  }, [])
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    const form = event.currentTarget
    const data = new FormData(form)
    const username = String(data.get('username')).trim()
    const password = String(data.get('password'))
    if (!username || !password) {
      setError(!username ? '请输入账号' : '请输入密码')
      form.querySelector<HTMLInputElement>(!username ? '#username' : '#password')?.focus()
      return
    }
    setBusy(true)
    setError('')
    const status = await session('POST', { username, password })
      .then((res) => res.status)
      .catch(() => 0)
    if (status === 204) return window.location.reload()
    setBusy(false)
    setError(
      status === 401
        ? '账号或密码错误'
        : status === 503
          ? '登录服务未就绪，请联系管理员'
          : status === 429
            ? '尝试次数过多，请稍后再试'
            : '暂时无法登录，请稍后重试',
    )
  }
  return (
    <main className="login">
      <form onSubmit={submit} onChange={() => setError('')}>
        <div className="brand">
          <span className="symbol">
            <svg
              aria-hidden="true"
              width="24"
              height="24"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
            >
              <rect x="6" y="6" width="12" height="12" rx="2" />
              <path d="M9 3v3m6-3v3M9 18v3m6-3v3M3 9h3m-3 6h3m12-6h3m-3 6h3" />
            </svg>
          </span>
          智能供应链平台
        </div>
        <h1>管理后台登录</h1>
        <label htmlFor="username">账号</label>
        <Input
          id="username"
          name="username"
          autoComplete="username"
          placeholder="请输入账号"
          prefix={<UserOutlined />}
          disabled={busy}
          maxLength={128}
        />
        <label htmlFor="password">密码</label>
        <Input.Password
          id="password"
          name="password"
          autoComplete="current-password"
          placeholder="请输入密码"
          prefix={<LockOutlined />}
          disabled={busy}
          maxLength={512}
        />
        <div className="loginError" role="alert">
          {error}
        </div>
        <ActionButton block type="primary" htmlType="submit" busy={busy}>
          登录
        </ActionButton>
      </form>
    </main>
  )
}
