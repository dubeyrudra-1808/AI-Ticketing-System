import { useCallback, useEffect } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { ArrowLeft, Lock } from 'lucide-react'
import AiPanel from '../components/AiPanel'
import Composer from '../components/Composer'
import { CustomerFacts, StaffFacts } from '../components/FactsPanel'
import { ErrorState } from '../components/ErrorState'
import { Deadline, Loading, Page, Priority, Status } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { useNotification } from '../context/NotificationContext'
import { percent } from '../lib/calibration'
import { dateTime, isActive, PRIORITIES, ROLES, STATUSES, TYPES, verdict } from '../lib/format'
import { useBusy, useLoad } from '../lib/hooks'
import api from '../services/api'

const POLL_MS = 2000

export default function TicketDetailPage() {
  const { id } = useParams()
  // The key gives every ticket its own state: no text or form value moves from one to the next.
  return <TicketDetail key={id} id={id} />
}

function TicketDetail({ id }) {
  const { user, isStaff } = useAuth()
  const notify = useNotification()
  const back = useLocation().state?.back ?? ''
  const [busy, run] = useBusy()
  const { data: ticket, error, loading, reload, setData } = useLoad(useCallback(() => api.ticket(id), [id]))

  const triaging = ['queued', 'running'].includes(ticket?.triage?.state)
  useEffect(() => {
    if (!triaging || loading) return
    const timer = setInterval(() => document.hidden || reload(), POLL_MS)
    return () => clearInterval(timer)
  }, [triaging, loading, reload])

  const backLink = (
    <Link to={`/tickets${back}`} className="link mb-3 inline-flex items-center gap-1.5">
      <ArrowLeft size={15} aria-hidden="true" />
      Back to tickets
    </Link>
  )
  if (!ticket) {
    return (
      <>
        {backLink}
        {error ? <ErrorState error={error} onRetry={error.status === 404 ? undefined : reload} /> : <Loading>Loading the ticket…</Loading>}
      </>
    )
  }

  /** Sends a change that answers with the whole ticket. Resolves to true when it was saved. */
  const save = async (request, message) => {
    try {
      const next = await request
      setData(next)
      notify(typeof message === 'function' ? message(next) : message)
      return true
    } catch (failure) {
      notify(failure.message, 'error')
      reload()
      return false
    }
  }
  const change = (body, message) => save(api.updateTicket(id, body), message)
  const review = (body) =>
    save(api.reviewTicket(id, body), (next) =>
      !ticket.assigned_to && next.assigned_to ? `Review saved. Assigned to ${next.assigned_to_name}.` : 'Review saved',
    )

  const canEdit = user.role === 'admin' || !ticket.assigned_to || ticket.assigned_to === user.id
  const number = ticket.number ? `#${ticket.number}` : 'Ticket'
  return (
    <>
      {backLink}
      <Page
        title={`${number} ${ticket.title}`}
        heading={
          <>
            <span className="mr-2 font-mono text-md font-normal text-ink2">{number}</span>
            {ticket.title}
          </>
        }
        intro={
          <div className="flex flex-wrap gap-x-5 gap-y-1">
            <Status value={ticket.status} />
            {isStaff && (
              <>
                <Priority value={ticket.priority} />
                {isActive(ticket) && <Deadline ticket={ticket} />}
                <span>{ticket.assigned_to_name ? `Assigned to ${ticket.assigned_to_name}` : 'Unassigned'}</span>
              </>
            )}
          </div>
        }
        actions={
          isStaff &&
          canEdit && (
            <div className="flex gap-2">
              {!ticket.assigned_to && (
                <button type="button" className="btn" disabled={busy} onClick={() => run(() => change({ assigned_to: user.id }, 'Assigned to you'))}>
                  Assign to me
                </button>
              )}
              {isActive(ticket) ? (
                <button type="button" className="btn" disabled={busy} onClick={() => run(() => change({ status: 'resolved' }, 'Ticket resolved'))}>
                  Resolve ticket
                </button>
              ) : (
                <button type="button" className="btn" disabled={busy} onClick={() => run(() => change({ status: 'open' }, 'Ticket reopened'))}>
                  Reopen ticket
                </button>
              )}
            </div>
          )
        }
      >
        {error && (
          <div className="mb-4">
            <ErrorState error={error} onRetry={reload} />
          </div>
        )}
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_21rem]">
          <div className="space-y-4">
            <section aria-label="Conversation">
              <ol className="space-y-3">
                <Message name={ticket.created_by_name ?? 'Customer'} role="user" at={ticket.created_at} body={ticket.description} />
                {ticket.comments.map((comment) => (
                  <Message
                    key={comment.id}
                    name={comment.author_name}
                    role={comment.author_role}
                    at={comment.created_at}
                    body={comment.body}
                    internal={comment.internal}
                  />
                ))}
              </ol>
            </section>
            <Composer ticket={ticket} onSent={reload} />
          </div>
          <div className="space-y-4">
            {isStaff ? (
              <>
                <AiPanel ticket={ticket} canEdit={canEdit} onReview={review} />
                <StaffFacts ticket={ticket} canEdit={canEdit} onSave={change} />
                <SimilarTickets id={id} />
                <Activity events={ticket.events} />
              </>
            ) : (
              <CustomerFacts ticket={ticket} />
            )}
          </div>
        </div>
      </Page>
    </>
  )
}

function Message({ name, role, at, body, internal }) {
  const look = internal
    ? 'border-2 border-dashed border-note-line bg-note'
    : role === 'user'
      ? 'border border-line bg-surface'
      : 'border border-l-4 border-line border-l-accent bg-surface'
  return (
    <li className={`rounded px-4 py-3 ${look}`}>
      <div className="mb-1 flex flex-wrap items-baseline justify-between gap-x-4 text-sm">
        <p>
          <span className="font-semibold">{name}</span> <span className="text-ink2">{ROLES[role].toLowerCase()}</span>
          {internal && (
            <span className="ml-2 inline-flex items-center gap-1 font-semibold text-note-ink">
              <Lock size={12} strokeWidth={2.5} aria-hidden="true" />
              Internal note
            </span>
          )}
        </p>
        <time dateTime={at} className="text-ink2">
          {dateTime(at)}
        </time>
      </div>
      <p className="whitespace-pre-wrap break-words">{body}</p>
    </li>
  )
}

function SimilarTickets({ id }) {
  const { data, error, reload } = useLoad(useCallback(() => api.similarTickets(id), [id]))
  return (
    <section aria-labelledby="similar-heading" className="panel p-4">
      <h2 id="similar-heading">Similar resolved tickets</h2>
      {error ? (
        <div className="mt-2">
          <ErrorState error={error} onRetry={reload} />
        </div>
      ) : !data ? (
        <Loading />
      ) : data.length === 0 ? (
        <p className="mt-2 text-ink2">None found. The answer to this one may help the next.</p>
      ) : (
        <ul className="mt-2 divide-y divide-line">
          {data.map((ticket) => (
            <li key={ticket.id} className="py-2 last:pb-0">
              <Link to={`/tickets/${ticket.id}`} className="link break-words">
                {ticket.number ? `#${ticket.number} ` : ''}
                {ticket.title}
              </Link>
              <p className="mt-0.5 line-clamp-3 break-words text-sm text-ink2">
                {ticket.resolution ?? 'Resolved without a written answer.'}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function eventText({ kind, data }) {
  switch (kind) {
    case 'created':
      return 'filed the ticket'
    case 'triaged':
      if (!data.priority) return 'could not read the ticket and asked for a review'
      return `${data.decision === 'auto' ? 'set' : 'suggested'} ${verdict(data)} (${percent(data.confidence)} sure)`
    case 'reviewed':
      if (data.agreed) return `confirmed the AI: ${verdict(data)}`
      return `${data.agreed === false ? 'corrected the AI to' : 'set'} ${verdict(data)}`
    case 'assigned':
      return data.to ? `assigned it to ${data.to}` : 'removed the assignee'
    case 'status_changed':
      return `changed the status to ${STATUSES[data.to].toLowerCase()}`
    case 'priority_changed':
      return `changed the priority to ${PRIORITIES[data.to].toLowerCase()}`
    case 'type_changed':
      return `changed the type to ${TYPES[data.to].toLowerCase()}`
    default:
      return kind.replaceAll('_', ' ')
  }
}

const Activity = ({ events }) => (
  <section aria-labelledby="activity-heading" className="panel p-4">
    <h2 id="activity-heading">Activity</h2>
    {events.length === 0 ? (
      <p className="mt-2 text-ink2">Nothing recorded for this ticket.</p>
    ) : (
      <ol className="mt-3 space-y-3 border-l-2 border-line pl-3 text-sm">
        {events.map((event) => (
          <li key={event.id}>
            <p className="break-words">
              <span className="font-medium">{event.actor_name}</span> {eventText(event)}
            </p>
            <time dateTime={event.created_at} className="text-xs text-ink2">
              {dateTime(event.created_at)}
            </time>
          </li>
        ))}
      </ol>
    )}
  </section>
)
