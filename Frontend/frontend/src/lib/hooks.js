import { useCallback, useEffect, useRef, useState } from 'react'
import { useAuth } from '../context/AuthContext'

/**
 * Runs `load` now and whenever it changes (pass a stable function). Old data stays visible while new data loads,
 * and an answer that arrives after a newer call or after setData() is dropped.
 */
export function useLoad(load) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const latest = useRef(0)

  const reload = useCallback(async () => {
    const call = ++latest.current
    setState((old) => ({ ...old, loading: true }))
    try {
      const data = await load()
      if (call === latest.current) setState({ data, error: null, loading: false })
    } catch (error) {
      if (call === latest.current) setState((old) => ({ ...old, error, loading: false }))
    }
  }, [load])

  const setData = useCallback((data) => {
    latest.current++
    setState({ data, error: null, loading: false })
  }, [])

  useEffect(() => {
    reload()
  }, [reload])

  return { ...state, reload, setData }
}

/** True from the click until the promise settles, so a button cannot send twice. */
export function useBusy() {
  const [busy, setBusy] = useState(false)
  const run = async (work) => {
    setBusy(true)
    try {
      await work()
    } finally {
      setBusy(false)
    }
  }
  return [busy, run]
}

export function useTitle(title) {
  const { app_name: appName } = useAuth().config
  useEffect(() => {
    document.title = `${title} · ${appName}`
  }, [title, appName])
}

export function useNow() {
  const [now, setNow] = useState(Date.now)
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000)
    return () => clearInterval(timer)
  }, [])
  return now
}

/** Unsent text that survives a reload or an expired session. Keyed by user: the next person to log in must not see it. */
export function useDraft(name) {
  const key = `draft:${useAuth().user.id}:${name}`
  const [text, setText] = useState(() => sessionStorage.getItem(key) ?? '')
  const update = (next) => {
    setText(next)
    if (next) sessionStorage.setItem(key, next)
    else sessionStorage.removeItem(key)
  }
  return [text, update]
}
