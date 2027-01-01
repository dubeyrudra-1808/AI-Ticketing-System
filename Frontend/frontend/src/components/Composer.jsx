import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Lock, PenLine, Send } from 'lucide-react'
import { useAuth } from '../context/AuthContext'
import { useNotification } from '../context/NotificationContext'
import { withoutDraftNotes } from '../lib/format'
import { useBusy, useDraft } from '../lib/hooks'
import api from '../services/api'

/** A reply and a note keep separate texts, so switching can never turn a private note into a public reply. */
export default function Composer({ ticket, onSent }) {
  const { isStaff } = useAuth()
  const notify = useNotification()
  const [internal, setInternal] = useState(false)
  const [reply, setReply] = useDraft(`${ticket.id}:reply`)
  const [note, setNote] = useDraft(`${ticket.id}:note`)
  const [draft, setDraft] = useState(null)
  const [sending, runSend] = useBusy()
  const [drafting, runDraft] = useBusy()

  if (!isStaff && ticket.status === 'closed') {
    return (
      <p className="panel p-4">
        This ticket is closed.{' '}
        <Link to="/tickets/new" className="link">
          File a new one
        </Link>{' '}
        if you still need help.
      </p>
    )
  }

  const text = internal ? note : reply
  const setText = internal ? setNote : setReply
  const body = isStaff && !internal ? withoutDraftNotes(reply) : text

  const send = (event) => {
    event.preventDefault()
    runSend(async () => {
      try {
        await api.addComment(ticket.id, { body, internal })
        setText('')
        if (!internal) setDraft(null)
        notify(internal ? 'Internal note saved' : 'Reply sent')
        await onSent()
      } catch (error) {
        notify(error.message, 'error')
      }
    })
  }

  const fillDraft = () =>
    runDraft(async () => {
      setInternal(false)
      try {
        const result = await api.draftReply(ticket.id)
        setReply(reply ? `${reply}\n\n${result.draft}` : result.draft)
        setDraft(result)
      } catch (error) {
        notify(error.message, 'error')
      }
    })

  const label = !isStaff ? 'Your reply' : internal ? 'Internal note' : 'Reply to customer'
  return (
    <form
      onSubmit={send}
      className={`rounded border-2 p-4 ${internal ? 'border-dashed border-note-line bg-note' : 'border-strong bg-surface'}`}
    >
      {isStaff && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <fieldset className="flex flex-wrap gap-x-5 gap-y-2">
            <legend className="sr-only">What to write</legend>
            <label className="flex items-center gap-2 font-medium">
              <input type="radio" name="kind" checked={!internal} onChange={() => setInternal(false)} />
              Reply to customer
            </label>
            <label className="flex items-center gap-2 font-medium">
              <input type="radio" name="kind" checked={internal} onChange={() => setInternal(true)} />
              Internal note
            </label>
          </fieldset>
          {!internal && (
            <button type="button" className="btn" onClick={fillDraft} disabled={drafting}>
              <PenLine size={15} aria-hidden="true" />
              {drafting ? 'Drafting…' : 'Draft a reply'}
            </button>
          )}
        </div>
      )}
      {internal && (
        <p className="mb-2 flex items-center gap-1.5 font-semibold text-note-ink">
          <Lock size={15} aria-hidden="true" />
          Only staff can see this note.
        </p>
      )}
      <label>
        <span className={isStaff ? 'sr-only' : 'label'}>{label}</span>
        <textarea
          value={text}
          onChange={(event) => setText(event.target.value)}
          readOnly={drafting || sending}
          required
          maxLength={5000}
          rows={Math.min(18, Math.max(6, text.split('\n').length + 2))}
          className={`input resize-y ${internal ? '!border-note-line' : ''}`}
        />
      </label>

      {!internal && draft && (
        <div className="mt-2 text-sm text-ink2">
          Drafted by {draft.model}. Check it before you send it.
          {draft.sources.length > 0 && (
            <>
              {' '}
              It is based on:
              <ul className="mt-1 space-y-0.5">
                {draft.sources.map((source) => (
                  <li key={source.id}>
                    <Link to={`/tickets/${source.id}`} className="link">
                      #{source.number} {source.title}
                    </Link>
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}
      {!internal && body !== text && (
        <p className="mt-2 text-sm text-ink2">
          The [Draft] line and markers like [#12] are for you. They are removed when you send.
        </p>
      )}
      {!isStaff && ticket.status === 'resolved' && (
        <p className="mt-2 text-sm text-ink2">This ticket is resolved. A reply opens it again.</p>
      )}

      <div className="mt-3 flex justify-end">
        <button type="submit" disabled={sending || drafting} className={`btn ${internal ? 'btn-note' : 'btn-primary'}`}>
          {internal ? <Lock size={15} aria-hidden="true" /> : <Send size={15} aria-hidden="true" />}
          {sending ? 'Saving…' : internal ? 'Save internal note' : 'Send reply'}
        </button>
      </div>
    </form>
  )
}
