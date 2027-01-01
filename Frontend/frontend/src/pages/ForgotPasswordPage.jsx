import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ErrorState } from '../components/ErrorState'
import GuestLayout from '../layouts/GuestLayout'
import { useBusy } from '../lib/hooks'
import api from '../services/api'

export default function ForgotPasswordPage() {
  const [answer, setAnswer] = useState(null)
  const [error, setError] = useState(null)
  const [busy, run] = useBusy()

  const submit = (event) => {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.target))
    run(async () => {
      setError(null)
      try {
        setAnswer((await api.forgotPassword(fields)).detail)
      } catch (failure) {
        setError(failure)
      }
    })
  }

  return (
    <GuestLayout title="Forgot password">
      <form onSubmit={submit} className="space-y-4">
        <h2>Get a link to choose a new password</h2>
        {error && <ErrorState error={error} />}
        <p role="status">{answer}</p>
        {!answer && (
          <>
            <label className="block">
              <span className="label">Email</span>
              <input name="email" type="email" autoComplete="username" required className="input" />
            </label>
            <button type="submit" disabled={busy} className="btn btn-primary w-full">
              {busy ? 'Sending…' : 'Send the link'}
            </button>
          </>
        )}
        <p>
          <Link to="/login" className="link">
            Back to log in
          </Link>
        </p>
      </form>
    </GuestLayout>
  )
}
