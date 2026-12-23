import { Suspense, lazy, useEffect, useState, useSyncExternalStore } from 'react'
import { createRoot } from 'react-dom/client'
import { App, Button, ConfigProvider, Result, Spin } from 'antd'
import zhCN from 'antd/locale/zh_CN'
import {
  ApiOutlined,
  ScheduleOutlined,
  TableOutlined,
  BarChartOutlined,
  ReadOutlined,
  BankOutlined,
} from '@ant-design/icons'
import { useResource } from '../../shared/resource'
import { access, checkHealth, checkProcess, listen } from './api'
import ActionButton from './ActionButton'
import { SessionWarning } from './SessionWarning'
import { explain } from './errors'
import './style.css'
import { Login, AccountMenu, SessionGate } from './Login'

const Products = lazy(() => import('./products/Products'))
const Rates = lazy(() => import('./rates/Rates'))
const News = lazy(() => import('./news/News'))
const Board = lazy(() => import('./board/Board'))
const CollectionCenter = lazy(() => import('./tasks/CollectionCenter'))
const pages = {
  products: { label: '商品与报价管理', icon: TableOutlined },
  rates: { label: '汇率与数据源管理', icon: BarChartOutlined },
  news: { label: '资讯管理', icon: ReadOutlined },
  company: { label: '企业看板', icon: BankOutlined },
  collection: { label: '采集中心', icon: ScheduleOutlined },
}
type Menu = keyof typeof pages
function route(): Menu {
  const name = window.location.hash.substring(1)
  return Object.hasOwn(pages, name) ? (name as Menu) : 'products'
}
function AuthenticatedConsole() {
  const session = useSyncExternalStore(listen, access)
  return session === 'expired' ? <Login expired /> : <Console />
}

function Console() {
  const [page, setPage] = useState(route)
  const [sku, setSku] = useState('')
  const [search, setSearch] = useState('')
  const [message, setMessage] = useState('')
  const [checking, setChecking] = useState(false)
  const session = useSyncExternalStore(listen, access)
  const health = useResource('ready', checkHealth)
  const paused = session !== 'ready'

  useEffect(() => {
    const onChange = () => {
      setPage(route())
      window.scrollTo(0, 0)
    }
    window.addEventListener('hashchange', onChange)
    return () => window.removeEventListener('hashchange', onChange)
  }, [])
  useEffect(() => {
    document.title = pages[page].label + ' · 智能供应链平台'
  }, [page])
  useEffect(() => {
    window.addEventListener('supply-resume', health.reload)
    return () => window.removeEventListener('supply-resume', health.reload)
  }, [health.reload])
  async function diagnose() {
    setChecking(true)
    try {
      const live = await checkProcess()
      setMessage(live.status === 'ok' ? '进程正常，请核对数据库、迁移和默认配图。' : '进程状态异常。')
    } catch {
      setMessage('无法连接 API 进程，请检查网络或网关。')
    } finally {
      setChecking(false)
    }
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <span className="symbol">
            <ApiOutlined />
          </span>
          智能供应链平台
        </div>
        <nav aria-label="管理导航">
          {(Object.keys(pages) as Menu[]).map((key) => {
            const { label, icon: Icon } = pages[key]
            return (
              <a
                href={'#' + key}
                key={key}
                aria-current={key === page ? 'page' : undefined}
                onClick={() => setSearch('')}
              >
                <Icon />
                {label}
              </a>
            )
          })}
        </nav>
        <AccountMenu />
      </aside>
      <main>
        <div className="workspace">
          <header className="pageHead">
            <h1>{pages[page].label}</h1>
          </header>
          {paused && <SessionWarning />}
          {health.error && (
            <Result
              status="warning"
              title={explain(health.error)}
              subTitle={message}
              extra={[
                <ActionButton key="live" busy={checking} onClick={diagnose}>
                  检查进程
                </ActionButton>,
                !paused && (
                  <Button type="primary" key="retry" onClick={health.reload}>
                    重试
                  </Button>
                ),
              ]}
            />
          )}
          {!health.data && health.loading && (
            <div className="loading">
              <Spin /> 正在检查服务…
            </div>
          )}
          {health.data && (
            <Suspense
              fallback={
                <div className="loading">
                  <Spin />
                </div>
              }
            >
              {page === 'products' && <Products search={search} select={setSku} />}
              {page === 'rates' && (
                <Rates
                  selected={sku}
                  select={setSku}
                  manage={(name) => {
                    setSearch(name)
                    window.location.hash = 'products'
                  }}
                />
              )}
              {page === 'news' && <News />}
              {page === 'company' && <Board />}
              {page === 'collection' && <CollectionCenter sku={sku} />}
            </Suspense>
          )}
        </div>
      </main>
    </div>
  )
}

createRoot(document.getElementById('root')!).render(
  <ConfigProvider
    locale={zhCN}
    button={{ autoInsertSpace: false }}
    theme={{
      token: {
        colorPrimary: '#2549c2',
        colorLink: '#2549c2',
        colorSuccess: '#166144',
        colorError: '#a32538',
        colorText: '#18243a',
        colorTextSecondary: '#546178',
        colorBorder: '#a6b2c5',
        borderRadius: 8,
        controlHeight: 40,
        fontFamily: 'Inter,"PingFang SC","Microsoft YaHei",system-ui,sans-serif',
      },
      components: {
        Table: {
          headerBg: '#f5f7fb',
          headerColor: '#546178',
          rowHoverBg: '#f5f7fb',
          borderColor: '#e0e5ee',
          cellPaddingBlockMD: 10,
          cellPaddingInlineMD: 14,
          headerSplitColor: 'transparent',
        },
        Modal: { borderRadiusLG: 12 },
        Button: { fontWeight: 550, primaryShadow: 'none' },
      },
    }}
  >
    <App>
      <SessionGate>
        <AuthenticatedConsole />
      </SessionGate>
    </App>
  </ConfigProvider>,
)
