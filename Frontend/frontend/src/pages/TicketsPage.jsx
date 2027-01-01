import { useCallback } from 'react'
import { Link, useLocation, useSearchParams } from 'react-router-dom'
import { Plus, Search } from 'lucide-react'
import { ErrorState } from '../components/ErrorState'
import { Deadline, Empty, Loading, Page, Priority, Select, Status } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { percent } from '../lib/calibration'
import { dateTime, PRIORITIES, STATUSES, TYPES, verdict } from '../lib/format'
import { useLoad } from '../lib/hooks'
import api from '../services/api'

const VIEWS = {
  review: { name: 'Needs review', query: { review: 'pending' }, empty: 'The AI has no open questions. New tickets it is unsure about show up here.' },
  mine: { name: 'Mine', query: { assigned: 'me' }, empty: 'Nothing is assigned to you. Pick something up from Unassigned.' },
  unassigned: { name: 'Unassigned', query: { assigned: 'none' }, empty: 'Every ticket has an owner.' },
  all: { name: 'All', query: {}, empty: 'No tickets yet.' },
}
const FILTERS = ['q', 'status', 'priority', 'ticket_type']

export default function TicketsPage() {
  const { isStaff } = useAuth()
  const { search } = useLocation()
  const [params, setParams] = useSearchParams()
  const view = isStaff ? (VIEWS[params.get('view')] ? params.get('view') : 'review') : 'all'
  const sort = params.get('sort') ?? (isStaff ? 'sla' : 'newest')
  const filtered = FILTERS.some((name) => params.get(name))

  const { data, error, loading, reload } = useLoad(
    useCallback(() => {
      const fromUrl = Object.fromEntries(['page', ...FILTERS].map((name) => [name, params.get(name)]))
      return api.tickets({ ...fromUrl, sort, ...VIEWS[view].query })
    }, [params, sort, view]),
  )

  const update = (changes) => {
    const next = new URLSearchParams(params)
    for (const [name, value] of Object.entries({ page: '', ...changes })) {
      if (value) next.set(name, value)
      else next.delete(name)
    }
    setParams(next)
  }
  const onFilter = (event) => update({ [event.target.name]: event.target.value })
  const clear = () => setParams(isStaff ? { view } : {})

  return (
    <Page
      title={isStaff ? 'Tickets' : 'My tickets'}
      actions={
        <Link to="/tickets/new" className="btn btn-primary">
          <Plus size={16} aria-hidden="true" />
          New ticket
        </Link>
      }
    >
      {isStaff && (
        <nav aria-label="Ticket views" className="mb-4 flex gap-5 overflow-x-auto border-b border-line">
          {Object.entries(VIEWS).map(([key, { name }]) => (
            <Link
              key={key}
              to={`?view=${key}`}
              aria-current={key === view ? 'page' : undefined}
              className={`-mb-px whitespace-nowrap border-b-2 px-0.5 pb-2 font-medium -outline-offset-2 ${
                key === view ? 'border-accent text-ink' : 'border-transparent text-ink2 hover:text-ink'
              }`}
            >
              {name}
            </Link>
          ))}
        </nav>
      )}

      <div className="mb-4 flex flex-wrap items-end gap-3">
        <form
          role="search"
          className="flex min-w-0 flex-1 basis-64 items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            update({ q: new FormData(event.target).get('q').trim() })
          }}
        >
          <label className="min-w-0 flex-1">
            <span className="label">Search title, text or number</span>
            {/* The key puts the URL's value back in the field after Back or Clear. */}
            <input
              key={params.get('q')}
              name="q"
              type="search"
              maxLength={200}
              defaultValue={params.get('q') ?? ''}
              className="input"
            />
          </label>
          <button type="submit" className="btn" aria-label="Search">
            <Search size={16} aria-hidden="true" />
          </button>
        </form>
        <div className={isStaff ? 'grid flex-1 basis-64 grid-cols-2 gap-3 md:basis-[32rem] md:grid-cols-4' : 'basis-40'}>
          <Select label="Status" name="status" empty="Any" options={{ active: 'Open or in progress', ...STATUSES }} value={params.get('status') ?? ''} onChange={onFilter} />
          {isStaff && (
            <>
              <Select label="Priority" name="priority" empty="Any" options={PRIORITIES} value={params.get('priority') ?? ''} onChange={onFilter} />
              <Select label="Type" name="ticket_type" empty="Any" options={TYPES} value={params.get('ticket_type') ?? ''} onChange={onFilter} />
              {view === 'review' ? (
                <p className="self-end pb-2 text-sm text-ink2">Most urgent first</p>
              ) : (
                <Select label="Sort by" name="sort" options={{ newest: 'Newest', sla: 'Deadline' }} value={sort} onChange={onFilter} />
              )}
            </>
          )}
        </div>
      </div>

      {error ? (
        <ErrorState error={error} onRetry={reload}>
          {error.status === 422 && (
            <button type="button" className="btn" onClick={clear}>
              Clear filters
            </button>
          )}
        </ErrorState>
      ) : !data ? (
        <Loading>Loading tickets…</Loading>
      ) : data.total === 0 ? (
        <Empty title={filtered ? 'No ticket matches these filters' : 'Nothing here'}>
          {filtered ? (
            <button type="button" className="btn mt-2" onClick={clear}>
              Clear filters
            </button>
          ) : isStaff ? (
            VIEWS[view].empty
          ) : (
            'File your first ticket and follow the answers here.'
          )}
        </Empty>
      ) : (
        <div aria-busy={loading} className={loading ? 'opacity-60' : ''}>
          {isStaff ? <StaffTable tickets={data.items} back={search} /> : <CustomerList tickets={data.items} back={search} />}
          <Pager {...data} onPage={(page) => update({ page: page > 1 ? String(page) : '' })} />
        </div>
      )}
    </Page>
  )
}

/** The link covers the nearest `relative` parent: one big target for the pointer, still one link for the keyboard. */
const TicketLink = ({ ticket, back }) => (
  <Link
    to={`/tickets/${ticket.id}`}
    state={{ back }}
    className="break-words font-medium -outline-offset-2 after:absolute after:inset-0 hover:text-accent"
  >
    {ticket.title}
  </Link>
)

const TicketNumber = ({ value }) => value && <span className="num text-ink2">#{value}</span>

function StaffTable({ tickets, back }) {
  const head = 'px-3 py-2 font-medium'
  const cell = 'px-3 py-2 align-top'
  return (
    <div className="panel">
      <table className="w-full text-left">
        <thead className="border-b border-line text-sm text-ink2">
          <tr>
            <th scope="col" className={head}>Ticket</th>
            <th scope="col" className={`${head} hidden md:table-cell`}>Deadline</th>
            <th scope="col" className={`${head} hidden md:table-cell`}>Priority</th>
            <th scope="col" className={`${head} hidden lg:table-cell`}>Type</th>
            <th scope="col" className={`${head} hidden md:table-cell`}>AI triage</th>
            <th scope="col" className={`${head} hidden lg:table-cell`}>Status</th>
            <th scope="col" className={`${head} hidden xl:table-cell`}>Assignee</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-line">
          {tickets.map((ticket) => (
            <tr key={ticket.id} className="hover:bg-accent-soft/60">
              <td className={`${cell} relative w-full max-w-0`}>
                <div className="flex gap-2.5">
                  <TicketNumber value={ticket.number} />
                  <div className="min-w-0">
                    <TicketLink ticket={ticket} back={back} />
                    <div className="text-sm text-ink2">{ticket.created_by_name ?? 'Unknown customer'}</div>
                    <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-sm md:hidden">
                      <Deadline ticket={ticket} />
                      <Priority value={ticket.priority} />
                      <Triage triage={ticket.triage} />
                    </div>
                  </div>
                </div>
              </td>
              <td className={`${cell} hidden md:table-cell`}><Deadline ticket={ticket} /></td>
              <td className={`${cell} hidden md:table-cell`}><Priority value={ticket.priority} /></td>
              <td className={`${cell} hidden lg:table-cell`}>{TYPES[ticket.ticket_type] ?? <None />}</td>
              <td className={`${cell} hidden whitespace-nowrap md:table-cell`}><Triage triage={ticket.triage} /></td>
              <td className={`${cell} hidden lg:table-cell`}><Status value={ticket.status} /></td>
              <td className={`${cell} hidden whitespace-nowrap xl:table-cell`}>{ticket.assigned_to_name ?? <None />}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

const None = () => <span className="text-ink2">None</span>

/** What the AI said, how sure it was, and whether that was applied. */
function Triage({ triage }) {
  if (!triage) return <span className="text-ink2">Not triaged</span>
  const { state, suggestion, confidence, decision, review } = triage
  if (state === 'queued' || state === 'running') return <span className="text-ink2">Reading…</span>
  if (!suggestion) return <span className="text-ink2">{review?.state === 'pending' ? 'Failed, needs review' : 'No suggestion'}</span>
  return (
    <span>
      <span className="num">{percent(confidence)}</span>{' '}
      {decision === 'auto' ? 'applied' : review?.state === 'pending' ? `suggests ${verdict(suggestion)}` : 'reviewed'}
    </span>
  )
}

const CustomerList = ({ tickets, back }) => (
  <ul className="panel divide-y divide-line">
    {tickets.map((ticket) => (
      <li key={ticket.id} className="relative flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 px-3 py-3 hover:bg-accent-soft/60">
        <div className="flex min-w-0 flex-1 basis-60 gap-2.5">
          <TicketNumber value={ticket.number} />
          <div className="min-w-0">
            <TicketLink ticket={ticket} back={back} />
            <div className="text-sm text-ink2">Last update {dateTime(ticket.updated_at ?? ticket.created_at)}</div>
          </div>
        </div>
        <Status value={ticket.status} />
      </li>
    ))}
  </ul>
)

function Pager({ page, page_size: size, total, onPage }) {
  const pages = Math.ceil(total / size)
  return (
    <div className="mt-3 flex flex-wrap items-center justify-between gap-3 text-ink2">
      <p role="status">
        {total} {total === 1 ? 'ticket' : 'tickets'}
        {page > pages && ', but none on this page'}
      </p>
      {(pages > 1 || page > 1) && (
        <nav aria-label="Pages" className="flex items-center gap-3">
          <button type="button" className="btn" disabled={page <= 1} onClick={() => onPage(Math.min(page - 1, pages))}>
            Previous
          </button>
          <span>
            Page {page} of {pages}
          </span>
          <button type="button" className="btn" disabled={page >= pages} onClick={() => onPage(page + 1)}>
            Next
          </button>
        </nav>
      )}
    </div>
  )
}
