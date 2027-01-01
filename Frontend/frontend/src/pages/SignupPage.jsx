import { useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { ErrorState } from '../components/ErrorState'
import { useAuth } from '../context/AuthContext'
import GuestLayout from '../layouts/GuestLayout'
import { useBusy } from '../lib/hooks'
import api from '../services/api'

export default function SignupPage() {
  const { signIn } = useAuth()
  const { state } = useLocation()
  const [error, setError] = useState(null)
  const [busy, run] = useBusy()

  const submit = (event) => {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.target))
    run(async () => {
      setError(null)
      try {
        signIn(await api.signup(fields))
      } catch (failure) {
        setError(failure)
      }
    })
  }

  return (
    <GuestLayout title="Sign up">
      <form onSubmit={submit} className="space-y-4">
        <h2>Create an account to file tickets and follow them</h2>
        {error && <ErrorState error={error} />}
        <label className="block">
          <span className="label">Full name (optional)</span>
          <input name="full_name" autoComplete="name" maxLength={100} className="input" />
        </label>
        <label className="block">
          <span className="label">Username</span>
          <input name="username" autoComplete="nickname" required minLength={3} maxLength={50} className="input" />
        </label>
        <label className="block">
          <span className="label">Email</span>
          <input name="email" type="email" autoComplete="username" required className="input" />
        </label>
        <label className="block">
          <span className="label">Password (at least 8 characters)</span>
          <input
            name="password"
            type="password"
            autoComplete="new-password"
            required
            minLength={8}
            maxLength={128}
            className="input"
          />
        </label>
        <button type="submit" disabled={busy} className="btn btn-primary w-full">
          {busy ? 'Creating your account…' : 'Sign up'}
        </button>
        <p className="text-ink2">
          Already have an account?{' '}
          <Link to="/login" state={state} className="link">
            Log in
          </Link>
        </p>
      </form>
    </GuestLayout>
  )
}
