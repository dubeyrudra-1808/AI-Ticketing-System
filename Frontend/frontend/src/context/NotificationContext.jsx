import { createContext, useCallback, useContext, useState } from 'react'
import { CircleAlert, CircleCheck, X } from 'lucide-react'

const NotificationContext = createContext(null)
let nextId = 0

export function NotificationProvider({ children }) {
  const [notifications, setNotifications] = useState([])

  const dismiss = (id) => setNotifications((all) => all.filter((n) => n.id !== id))

  const notify = useCallback((message, type = 'success') => {
    const id = ++nextId
    setNotifications((all) => [...all, { id, message, type }])
    setTimeout(() => dismiss(id), type === 'error' ? 12_000 : 5_000)
  }, [])

  return (
    <NotificationContext.Provider value={notify}>
      {children}
      {/* Always in the page: screen readers only announce changes inside a region they already know. */}
      <div role="status" className="fixed inset-x-4 bottom-4 z-50 space-y-2 sm:left-auto sm:w-96">
        {notifications.map(({ id, message, type }) => {
          const Icon = type === 'error' ? CircleAlert : CircleCheck
          return (
            <div key={id} className="flex items-start gap-3 rounded bg-bar p-3 text-bar-ink shadow-lg ring-1 ring-bar-dim/40">
              <Icon size={18} aria-hidden="true" className="mt-0.5 shrink-0 text-bar-dim" />
              <p className="min-w-0 flex-1 break-words">{message}</p>
              <button type="button" onClick={() => dismiss(id)} aria-label="Dismiss" className="-m-1 p-1 outline-bar-ink">
                <X size={16} aria-hidden="true" />
              </button>
            </div>
          )
        })}
      </div>
    </NotificationContext.Provider>
  )
}

export const useNotification = () => useContext(NotificationContext)
