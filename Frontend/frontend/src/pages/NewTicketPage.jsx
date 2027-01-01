import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ErrorState } from '../components/ErrorState'
import { Page } from '../components/ui'
import { useNotification } from '../context/NotificationContext'
import { useBusy, useDraft } from '../lib/hooks'
import api from '../services/api'

export default function NewTicketPage() {
  const notify = useNotification()
  const navigate = useNavigate()
  const [title, setTitle] = useDraft('new:title')
  const [description, setDescription] = useDraft('new:description')
  const [error, setError] = useState(null)
  const [busy, run] = useBusy()

  const submit = (event) => {
    event.preventDefault()
    run(async () => {
      setError(null)
      try {
        const ticket = await api.createTicket({ title, description })
        setTitle('')
        setDescription('')
        notify(`Ticket #${ticket.number} filed`)
        navigate(`/tickets/${ticket.id}`, { replace: true })
      } catch (failure) {
        setError(failure)
      }
    })
  }

  return (
    <Page title="New ticket" intro="Say what you tried, what happened and what you expected. Leave out passwords and card numbers.">
      <form onSubmit={submit} className="panel max-w-3xl space-y-4 p-4">
        {error && <ErrorState error={error} />}
        <label className="block">
          <span className="label">Title</span>
          <input
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            required
            minLength={3}
            maxLength={200}
            placeholder="Export to CSV stops at row 500"
            className="input"
          />
        </label>
        <label className="block">
          <span className="label">Description</span>
          <textarea
            value={description}
            onChange={(event) => setDescription(event.target.value)}
            required
            maxLength={10_000}
            rows={10}
            className="input resize-y"
          />
        </label>
        <button type="submit" disabled={busy} className="btn btn-primary">
          {busy ? 'Filing…' : 'File ticket'}
        </button>
      </form>
    </Page>
  )
}
