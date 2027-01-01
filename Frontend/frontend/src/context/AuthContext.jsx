import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { ErrorState } from '../components/ErrorState'
import api from '../services/api'
import { useNotification } from './NotificationContext'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const notify = useNotification()
  const [session, setSession] = useState({ state: 'loading' })
  const [slow, setSlow] = useState(false)

  const start = useCallback(async () => {
    setSession({ state: 'loading' })
    setSlow(false)
    const timer = setTimeout(() => setSlow(true), 4000)
    try {
      const me = api.hasToken()
        ? api.me().catch((error) => {
            if (error.status === 401) return null
            throw error
          })
        : null
      const [config, user] = await Promise.all([api.config(), me])
      setSession({ state: 'ready', config, user, loggedOut: false })
    } catch (error) {
      setSession({ state: 'failed', error })
    } finally {
      clearTimeout(timer)
    }
  }, [])

  useEffect(() => {
    api.onExpired(() => {
      setSession((old) => ({ ...old, user: null }))
      notify('Your session has expired. Log in again to continue where you were.', 'error')
    })
    start()
  }, [start, notify])

  if (session.state === 'loading') {
    return (
      <main className="grid min-h-screen place-content-center p-6 text-center text-ink2" role="status">
        {slow ? 'The server is starting. On a free host this can take up to a minute.' : 'Loading…'}
      </main>
    )
  }
  if (session.state === 'failed') {
    return (
      <main className="mx-auto grid min-h-screen max-w-md place-content-center p-6">
        <ErrorState error={session.error} onRetry={start} />
      </main>
    )
  }

  const signIn = ({ access_token: token, user }) => {
    api.setToken(token)
    setSession((old) => ({ ...old, user, loggedOut: false }))
  }
  const logout = () => {
    api.setToken(null)
    sessionStorage.clear()
    setSession((old) => ({ ...old, user: null, loggedOut: true }))
  }

  const { user, config, loggedOut } = session
  const isStaff = user !== null && user.role !== 'user'
  return (
    <AuthContext.Provider value={{ user, isStaff, config, loggedOut, signIn, logout }}>{children}</AuthContext.Provider>
  )
}

export const useAuth = () => useContext(AuthContext)
