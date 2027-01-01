import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { ErrorState } from '../components/ErrorState'
import { NewPassword } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import GuestLayout from '../layouts/GuestLayout'
import { useBusy } from '../lib/hooks'
import api from '../services/api'

export default function ResetPasswordPage() {
  const { signIn } = useAuth()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const [error, setError] = useState(null)
  const [busy, run] = useBusy()

  const submit = (event) => {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(event.target))
    run(async () => {
      setError(null)
      try {
        signIn(await api.resetPassword({ ...fields, token: params.get('token') ?? '' }))
        navigate('/', { replace: true })
      } catch (failure) {
        setError(failure)
      }
    })
  }

  return (
    <GuestLayout title="New password">
      <form onSubmit={submit} className="space-y-4">
        <h2>Choose a new password</h2>
        {error && <ErrorState error={error} />}
        <NewPassword />
        <button type="submit" disabled={busy} className="btn btn-primary w-full">
          {busy ? 'Saving…' : 'Save and log in'}
        </button>
        <p>
          <Link to="/forgot-password" className="link">
            Get a new link
          </Link>
        </p>
      </form>
    </GuestLayout>
  )
}
