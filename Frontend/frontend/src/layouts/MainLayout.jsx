import { useEffect, useRef } from 'react'
import { Link, NavLink, Outlet, useLocation } from 'react-router-dom'
import { LogOut } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { ROLES } from '../lib/format'

const navItem = ({ isActive }) =>
  `border-b-2 px-1 py-2.5 font-medium outline-bar-ink hover:text-bar-ink ${
    isActive ? 'border-bar-ink text-bar-ink' : 'border-transparent text-bar-dim'
  }`

export default function MainLayout() {
  const { user, isStaff, config, logout } = useAuth()
  const { pathname } = useLocation()
  const main = useRef(null)
  const shownPath = useRef(pathname)

  useEffect(() => {
    if (shownPath.current === pathname) return
    shownPath.current = pathname
    // A new page starts at its top, for the eyes and for the keyboard.
    window.scrollTo(0, 0)
    main.current.focus({ preventScroll: true })
  }, [pathname])

  return (
    <>
      <a href="#main" className="btn sr-only focus:not-sr-only focus:!fixed focus:left-2 focus:top-2 focus:z-50 focus:!px-3 focus:!py-1.5">
        Skip to content
      </a>
      <header className="bg-bar text-bar-ink">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-8 px-4">
          <div className="flex min-w-0 items-center gap-2.5 py-2.5 font-semibold">
            <img src="/favicon.svg" alt="" width="22" height="22" />
            <span className="truncate">{config.app_name}</span>
          </div>
          <nav aria-label="Main" className="order-last -mb-px flex basis-full gap-5 md:order-none md:basis-auto">
            {isStaff && (
              <NavLink to="/" end className={navItem}>
                Overview
              </NavLink>
            )}
            <NavLink to="/tickets" className={navItem}>
              {isStaff ? 'Tickets' : 'My tickets'}
            </NavLink>
            {isStaff && (
              <NavLink to="/autonomy" className={navItem}>
                Autonomy
              </NavLink>
            )}
            {user.role === 'admin' && (
              <NavLink to="/admin" className={navItem}>
                Admin
              </NavLink>
            )}
          </nav>
          <div className="ml-auto flex min-w-0 items-center gap-3">
            <Link to="/account" title="Your account" className="min-w-0 truncate text-sm text-bar-dim outline-bar-ink hover:text-bar-ink">
              {user.full_name || user.username}
              <span className="hidden sm:inline">, {ROLES[user.role].toLowerCase()}</span>
            </Link>
            <button
              type="button"
              onClick={logout}
              className="inline-flex shrink-0 items-center gap-1.5 rounded px-2 py-1.5 font-medium outline-bar-ink hover:bg-bar-dim/20"
            >
              <LogOut size={15} aria-hidden="true" />
              Log out
            </button>
          </div>
        </div>
      </header>
      {config.demo_mode && (
        <p className="border-b border-line bg-sunken px-4 py-1.5 text-center text-sm text-ink2">
          Demo with invented data. Log out to switch between customer, agent and admin.
        </p>
      )}
      <main id="main" ref={main} tabIndex={-1} className="mx-auto max-w-7xl px-4 py-6 outline-none">
        <Outlet />
      </main>
    </>
  )
}
