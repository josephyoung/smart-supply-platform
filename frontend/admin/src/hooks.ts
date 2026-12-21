import { useEffect, useRef } from 'react'
import { today } from '../../shared/format'

export function useRefresh(...actions: Array<() => void>) {
  const current = useRef(actions)
  current.current = actions
  useEffect(() => {
    let date = today()
    const refresh = () => {
      current.current.forEach((fn) => fn())
    }
    const show = () => {
      if (!document.hidden) refresh()
    }
    const timer = setInterval(() => {
      if (date !== today()) {
        date = today()
        refresh()
      }
    }, 15000)
    window.addEventListener('supply-resume', refresh)
    document.addEventListener('visibilitychange', show)
    return () => {
      window.removeEventListener('supply-resume', refresh)
      document.removeEventListener('visibilitychange', show)
      clearInterval(timer)
    }
  }, [])
}
