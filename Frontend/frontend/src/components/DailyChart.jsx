import { useState } from 'react'

const SERIES = [
  ['created', 'Created', 'bg-created'],
  ['resolved', 'Resolved', 'bg-resolved'],
]

// The API counts UTC days, so they are shown as UTC days.
const utc = (options) => new Intl.DateTimeFormat(undefined, { timeZone: 'UTC', ...options })
const longDay = utc({ weekday: 'short', day: 'numeric', month: 'short' })
const month = utc({ month: 'short' })

/** Smallest 1, 2, 5, 10, 20, 50… that covers `max` in four steps. */
function tickStep(max) {
  for (let size = 1; ; size *= 10) {
    for (const digit of [1, 2, 5]) if (digit * size * 4 >= max) return digit * size
  }
}

/** Grouped columns per day. Pointing at a day, or the arrow keys, puts that day's numbers in the legend. */
export default function DailyChart({ daily }) {
  const [active, setActive] = useState(null)
  const max = Math.max(...daily.flatMap((day) => [day.created, day.resolved]))
  if (max === 0) return <p className="py-8 text-center text-ink2">No ticket was created or resolved in the last 14 days.</p>

  const step = tickStep(max)
  const top = Math.ceil(max / step) * step
  const ticks = Array.from({ length: top / step + 1 }, (_, i) => i * step)
  const shown = active === null ? daily : [daily[active]]
  const total = (key) => shown.reduce((sum, day) => sum + day[key], 0)

  const onKeyDown = (event) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key]
    if (!move) return
    event.preventDefault()
    setActive((old) => (old === null ? daily.length - 1 : Math.min(daily.length - 1, Math.max(0, old + move))))
  }

  return (
    <div>
      <div role="status" className="mb-3 flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
        {SERIES.map(([key, name, color]) => (
          <span key={key} className="flex items-center gap-1.5">
            <span aria-hidden="true" className={`h-2.5 w-2.5 rounded-[2px] ${color}`} />
            <span className="font-semibold tabular-nums">{total(key)}</span>
            <span className="text-ink2">{name.toLowerCase()}</span>
          </span>
        ))}
        <span className="text-ink2">{active === null ? 'in 14 days' : longDay.format(new Date(daily[active].date))}</span>
      </div>

      <div className="flex gap-2">
        <div aria-hidden="true" className="relative h-44 w-6 shrink-0 text-right text-xs tabular-nums text-ink2">
          {ticks.map((tick) => (
            <span key={tick} className="absolute right-0 translate-y-1/2" style={{ bottom: `${(tick / top) * 100}%` }}>
              {tick}
            </span>
          ))}
        </div>
        <div
          role="group"
          tabIndex={0}
          aria-label="Created and resolved tickets per day. Use the left and right arrow keys to read one day."
          onKeyDown={onKeyDown}
          onBlur={() => setActive(null)}
          onPointerLeave={() => setActive(null)}
          className="relative flex min-w-0 flex-1"
        >
          <div aria-hidden="true" className="absolute inset-x-0 top-0 h-44">
            {ticks.map((tick) => (
              <div
                key={tick}
                className={`absolute inset-x-0 border-t ${tick === 0 ? 'border-strong' : 'border-line'}`}
                style={{ bottom: `${(tick / top) * 100}%` }}
              />
            ))}
          </div>
          {daily.map((day, index) => {
            const date = new Date(day.date)
            return (
              <div key={day.date} aria-hidden="true" onPointerEnter={() => setActive(index)} className="relative min-w-0 flex-1">
                <div className={`flex h-44 items-end justify-center gap-[2px] px-[1px] ${index === active ? 'bg-ink/10' : ''}`}>
                  {SERIES.map(([key, , color]) => (
                    <div
                      key={key}
                      className={`w-full max-w-[14px] rounded-t ${color}`}
                      style={{ height: `${(day[key] / top) * 100}%` }}
                    />
                  ))}
                </div>
                <div className="pt-1 text-center text-xs tabular-nums text-ink2">
                  {date.getUTCDate()}
                  {(index === 0 || date.getUTCDate() === 1) && <div>{month.format(date)}</div>}
                </div>
              </div>
            )
          })}
        </div>
      </div>

      <details className="mt-3 text-sm">
        <summary className="cursor-pointer text-accent">Show as a table</summary>
        <table className="mt-2 w-full max-w-sm text-left tabular-nums">
          <thead className="text-ink2">
            <tr>
              <th scope="col" className="py-1 font-medium">Day</th>
              <th scope="col" className="py-1 text-right font-medium">Created</th>
              <th scope="col" className="py-1 text-right font-medium">Resolved</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {daily.map((day) => (
              <tr key={day.date}>
                <th scope="row" className="py-1 font-normal">{longDay.format(new Date(day.date))}</th>
                <td className="py-1 text-right">{day.created}</td>
                <td className="py-1 text-right">{day.resolved}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  )
}
