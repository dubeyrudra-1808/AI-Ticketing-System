import { Link } from 'react-router-dom'
import { CircleAlert } from 'lucide-react'
import DailyChart from '../components/DailyChart'
import { ErrorState } from '../components/ErrorState'
import { Empty, Loading, Page, Priority } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { duration, PRIORITIES } from '../lib/format'
import { useLoad } from '../lib/hooks'
import api from '../services/api'

export default function OverviewPage() {
  const { user } = useAuth()
  const { data, error, reload } = useLoad(api.overview)
  return (
    <Page
      title="Overview"
      intro={
        user.role === 'moderator' &&
        'These numbers cover the whole team. The lists behind them show tickets that are yours or unassigned.'
      }
    >
      {error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : !data ? (
        <Loading>Loading the numbers…</Loading>
      ) : data.total === 0 ? (
        <Empty title="No tickets yet">
          Numbers appear here once customers file tickets.{' '}
          <Link to="/tickets/new" className="link">
            File a first one
          </Link>
        </Empty>
      ) : (
        <Numbers {...data} />
      )}
    </Page>
  )
}

function Numbers({ needs_review: review, sla_breached: breached, by_status: status, by_priority: open, median_first_response_minutes: median, daily }) {
  const most = Math.max(...Object.values(open), 1)
  return (
    <div className="space-y-6">
      <section aria-label="Now" className="panel grid grid-cols-3 md:grid-cols-[1.5fr_1fr_1fr_1fr]">
        <div className="col-span-3 flex flex-wrap items-center justify-between gap-x-6 gap-y-3 border-b border-line p-4 md:col-span-1 md:border-b-0">
          <Link to="/tickets?view=review" className="group flex items-center gap-3">
            <span className="text-2xl font-semibold">{review}</span>
            <span className="max-w-[10rem] group-hover:underline">{review === 1 ? 'ticket needs' : 'tickets need'} a person&apos;s decision</span>
          </Link>
          {review > 0 && (
            <Link to="/tickets?view=review" className="btn btn-primary">
              Start reviewing
            </Link>
          )}
        </div>
        <Figure to="/tickets?view=all&sort=sla&status=active" label="past the deadline">
          <span className={`flex items-center gap-1.5 ${breached ? 'text-bad' : ''}`}>
            {breached > 0 && <CircleAlert size={20} aria-hidden="true" />}
            {breached}
          </span>
        </Figure>
        <Figure to="/tickets?view=all&sort=sla&status=active" label="open or in progress">
          {status.open + status.in_progress}
        </Figure>
        <Figure to="/tickets?view=all&sort=newest" label="median first reply">
          {median === null ? 'None' : duration(median * 60_000)}
        </Figure>
      </section>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <section aria-labelledby="daily-heading" className="panel p-4">
          <h2 id="daily-heading" className="mb-2">
            Created and resolved per day
          </h2>
          <DailyChart daily={daily} />
        </section>
        <section aria-labelledby="priority-heading" className="panel p-4">
          <h2 id="priority-heading" className="mb-2">
            Open tickets by priority
          </h2>
          <ul>
            {Object.keys(PRIORITIES).map((priority) => (
              <li key={priority}>
                <Link
                  to={`/tickets?view=all&sort=sla&status=active&priority=${priority}`}
                  className="-mx-2 grid grid-cols-[5.5rem_1fr_2rem] items-center gap-3 rounded px-2 py-2 hover:bg-sunken"
                >
                  <Priority value={priority} />
                  <span aria-hidden="true" className="h-2.5">
                    <span className="block h-full rounded-r bg-resolved" style={{ width: `${(open[priority] / most) * 100}%` }} />
                  </span>
                  <span className="text-right font-semibold tabular-nums">{open[priority]}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      </div>
    </div>
  )
}

const Figure = ({ to, label, children }) => (
  <Link to={to} className="group border-line p-3 first:border-l-0 hover:bg-sunken md:border-l md:p-4 [&+&]:border-l">
    <span className="block text-lg font-semibold sm:text-xl">{children}</span>
    <span className="text-sm text-ink2 group-hover:underline">{label}</span>
  </Link>
)
