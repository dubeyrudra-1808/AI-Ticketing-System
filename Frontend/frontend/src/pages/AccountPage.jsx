import { useState } from 'react'
import { ErrorState } from '../components/ErrorState'
import { NewPassword, Page } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { useNotification } from '../context/NotificationContext'
import { useBusy } from '../lib/hooks'
import api from '../services/api'

export default function AccountPage() {
  const { user, config, signIn } = useAuth()
  const notify = useNotification()
  const [error, setError] = useState(null)
  const [busy, run] = useBusy()

  const submit = (event) => {
    event.preventDefault()
    const form = event.target
    const fields = Object.fromEntries(new FormData(form))
    run(async () => {
      setError(null)
      try {
        signIn(await api.changePassword(fields))
        form.reset()
        notify('Password changed. Your other sessions have ended.', 'success')
      } catch (failure) {
        setError(failure)
      }
    })
  }

  return (
    <Page title="Your account" intro={`${user.username}, ${user.email}`}>
      <form onSubmit={submit} className="panel max-w-md space-y-4 p-4">
        <h2>Change password</h2>
        {error && <ErrorState error={error} />}
        {config.demo_mode && <p className="text-ink2">Passwords cannot be changed in the demo.</p>}
        <fieldset disabled={config.demo_mode || busy} className="space-y-4">
          <label className="block">
            <span className="label">Current password</span>
            <input name="current_password" type="password" autoComplete="current-password" required className="input" />
          </label>
          <NewPassword />
          <button type="submit" className="btn btn-primary">
            {busy ? 'Saving…' : 'Change password'}
          </button>
        </fieldset>
      </form>
    </Page>
  )
}
