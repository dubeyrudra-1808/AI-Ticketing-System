import { Archive, Circle, CircleCheck, CircleDot, Clock } from 'lucide-react'
import { duration, isActive, PRIORITIES, STATUSES } from '../lib/format'
import { useNow, useTitle } from '../lib/hooks'

export const NewPassword = () => (
  <label className="block">
    <span className="label">New password (at least 8 characters)</span>
    <input
      name="new_password"
      type="password"
      autoComplete="new-password"
      required
      minLength={8}
      maxLength={128}
      className="input"
    />
  </label>
)

export function Page({ title, heading = title, intro, actions, children }) {
  useTitle(title)
  return (
    <>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 max-w-3xl">
          <h1 className="break-words">{heading}</h1>
          {intro && <div className="mt-1 text-ink2">{intro}</div>}
        </div>
        {actions}
      </div>
      {children}
    </>
  )
}

export const Loading = ({ children = 'Loading…' }) => (
  <p role="status" className="py-6 text-ink2">
    {children}
  </p>
)

export const Empty = ({ title, children }) => (
  <div className="panel px-4 py-8 text-center">
    <p className="font-semibold">{title}</p>
    <div className="mx-auto mt-1 max-w-prose text-ink2">{children}</div>
  </div>
)

/** `options` maps value to text. `empty` adds a first option with an empty value. */
export const Select = ({ label, options, empty, ...props }) => (
  <label className="block min-w-0">
    <span className="label">{label}</span>
    <select className="input" {...props}>
      {empty && <option value="">{empty}</option>}
      {Object.entries(options).map(([value, text]) => (
        <option key={value} value={value}>
          {text}
        </option>
      ))}
    </select>
  </label>
)

const LEVELS = { low: 1, medium: 2, high: 3, urgent: 4 }
const LEVEL_COLORS = { high: 'text-warn', urgent: 'text-bad' }

export const Priority = ({ value }) => (
  <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
    <svg viewBox="0 0 15 12" aria-hidden="true" className={`h-3 w-4 ${LEVEL_COLORS[value] ?? 'text-ink2'}`}>
      {[1, 2, 3, 4].map((n) => (
        <rect
          key={n}
          x={(n - 1) * 4}
          y={12 - n * 3}
          width="3"
          height={n * 3}
          className={n <= LEVELS[value] ? 'fill-current' : 'fill-line'}
        />
      ))}
    </svg>
    {PRIORITIES[value]}
  </span>
)

const STATUS_ICONS = {
  open: [Circle, 'text-accent'],
  in_progress: [CircleDot, 'text-accent'],
  resolved: [CircleCheck, 'text-good'],
  closed: [Archive, 'text-ink2'],
}

export function Status({ value }) {
  const [Icon, color] = STATUS_ICONS[value]
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
      <Icon size={14} strokeWidth={2.5} aria-hidden="true" className={color} />
      {STATUSES[value]}
    </span>
  )
}

/** Time left until the SLA deadline, or how it ended. */
export function Deadline({ ticket }) {
  const now = useNow()
  const active = isActive(ticket)
  if (!ticket.sla_due_at || (!active && !ticket.resolved_at)) return <span className="text-ink2">No deadline</span>
  if (!active) return <span className="text-ink2">{ticket.sla_breached ? 'Missed' : 'Met'}</span>

  const left = new Date(ticket.sla_due_at) - now
  const color = left < 0 ? 'font-semibold text-bad' : left < 3_600_000 ? 'font-semibold text-warn' : ''
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap tabular-nums ${color}`}>
      {left < 3_600_000 && <Clock size={14} strokeWidth={2.5} aria-hidden="true" />}
      {left < 0 ? `${duration(-left)} overdue` : `${duration(left)} left`}
    </span>
  )
}
