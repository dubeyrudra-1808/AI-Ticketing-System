import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { ErrorState } from '../components/ErrorState'
import { useAuth } from '../context/AuthContext'
import GuestLayout from '../layouts/GuestLayout'
import { useBusy } from '../lib/hooks'
import api from '../services/api'

const DEMO_ROLES = [
  ['user', 'customer', 'File a ticket and follow it'],
  ['moderator', 'agent', 'Check the AI and answer customers'],
  ['admin', 'admin', 'See every ticket and who works on it'],
]

export default function LoginPage() {
  const { config, signIn } = useAuth()
  const { state } = useLocation()
  const [error, setError] = useState(null)
  const [busy, run] = useBusy()

  const enter = (request) =>
    run(async () => {
      setError(null)
      try {
        signIn(await request())
      } catch (failure) {
        setError(failure)
      }
    })

  const submit = (event) => {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.target))
    enter(() => api.login(fields))
  }

  return (
    <GuestLayout title="Log in">
      {error && <ErrorState error={error} />}
      {config.demo_mode && (
        <section aria-labelledby="demo-heading">
          <h2 id="demo-heading">Try the demo, no account needed</h2>
          <div className="panel mt-2 divide-y divide-line">
            {DEMO_ROLES.map(([role, name, what]) => (
              <button
                key={role}
                type="button"
                disabled={busy}
                onClick={() => enter(() => api.demoLogin(role))}
                className="flex w-full flex-wrap items-baseline justify-between gap-x-4 px-3 py-2.5 text-left hover:bg-accent-soft disabled:opacity-60"
              >
                <span className="font-semibold text-accent">Enter as {name}</span>
                <span className="text-sm text-ink2">{what}</span>
              </button>
            ))}
          </div>
        </section>
      )}
      <form onSubmit={submit} className="space-y-4">
        <h2>{config.demo_mode ? 'Or log in with an account' : 'Log in'}</h2>
        <label className="block">
          <span className="label">Email</span>
          <input name="email" type="email" autoComplete="username" required className="input" />
        </label>
        <label className="block">
          <span className="label">Password</span>
          <input name="password" type="password" autoComplete="current-password" required className="input" />
        </label>
        <button type="submit" disabled={busy} className="btn btn-primary w-full">
          {busy ? 'Logging in…' : 'Log in'}
        </button>
        {config.email_enabled && (
          <p>
            <Link to="/forgot-password" className="link">
              Forgot your password?
            </Link>
          </p>
        )}
        <p className="text-ink2">
          No account?{' '}
          <Link to="/signup" state={state} className="link">
            Sign up
          </Link>
        </p>
      </form>
    </GuestLayout>
  )
}
