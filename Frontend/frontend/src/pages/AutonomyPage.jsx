import { Fragment } from 'react'
import { Link } from 'react-router-dom'
import { Check, UserRound } from 'lucide-react'
import { ErrorState } from '../components/ErrorState'
import { Empty, Loading, Page } from '../components/ui'
import { percent, reviewsNeeded } from '../lib/calibration'
import { useLoad } from '../lib/hooks'
import api from '../services/api'

export default function AutonomyPage() {
  const { data, error, reload } = useLoad(api.aiStats)
  return (
    <Page
      title="Autonomy"
      intro={
        data &&
        `The AI may act on its own only at confidence levels where people have been shown to agree with it at least ${percent(data.target)} of the time. Everything else waits for a person.`
      }
    >
      {error ? <ErrorState error={error} onRetry={reload} /> : data ? <Report stats={data} /> : <Loading>Loading the evidence…</Loading>}
    </Page>
  )
}

function Report({ stats }) {
  // The model in use comes first. Older models keep their own record, because evidence never carries over.
  const models = [...stats.models].sort((a, b) => (b.model === stats.active_model) - (a.model === stats.active_model))
  return (
    <div className="space-y-6">
      {stats.ai_error && (
        <p role="alert" className="panel border-l-4 border-l-bad p-4">
          <strong>{PROVIDERS[stats.provider]} is not answering ({stats.ai_error}).</strong> The built-in model stands in for it.
          Check the API key, its billing and its quota.
        </p>
      )}
      <dl className="panel grid grid-cols-2 gap-x-6 gap-y-4 p-4 lg:grid-cols-4">
        <Figure
          name="Handled automatically"
          value={stats.triaged ? percent(stats.auto / stats.triaged) : 'None yet'}
          detail={`${stats.auto} of ${stats.triaged} triaged tickets`}
        />
        <Figure
          name="Overturned by a person"
          value={stats.overturned}
          detail={`of ${stats.auto} automatic. ${percent(stats.audit_rate)} of them get a spot check.`}
        />
        <Figure
          name="Time to triage"
          value={stats.latency_p50_ms === null ? 'None yet' : milliseconds(stats.latency_p50_ms)}
          detail={stats.latency_p95_ms === null ? 'No ticket triaged' : `median. 95% within ${milliseconds(stats.latency_p95_ms)}.`}
        />
        <Figure name="Model in use" value={<span className="break-all font-mono text-base">{stats.active_model}</span>} detail={PROVIDERS[stats.provider]} />
      </dl>

      {models.length === 0 ? (
        <Empty title="No evidence yet, so nothing is automatic">
          No ticket has been triaged. New tickets will all wait for a person. Once a confidence band has{' '}
          {reviewsNeeded({ n: 0, agreed: 0 }, stats)} reviews and people agreed with the AI every time, the AI may act there. Each
          disagreement raises that number.
        </Empty>
      ) : (
        models.map((model) => <Ladder key={model.model} model={model} stats={stats} />)
      )}
    </div>
  )
}

const PROVIDERS = { local: 'Built in, runs on this server', gemini: 'Google Gemini' }

const milliseconds = (ms) => (ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`)

const Figure = ({ name, value, detail }) => (
  <div>
    <dt className="text-sm text-ink2">{name}</dt>
    <dd className="text-lg font-semibold">{value}</dd>
    <dd className="text-sm text-ink2">{detail}</dd>
  </div>
)

/** Confidence bands from sure to unsure. The gate is the line under the last band the AI has earned. */
function Ladder({ model: { model, reviewed, agreement, threshold, bands }, stats }) {
  const topDown = [...bands].reverse()
  const earned = topDown.filter((band) => band.trusted).length
  const cell = 'px-3 align-middle'
  const gate = (
    <tr>
      <td colSpan={4} className="border-t-[3px] border-accent bg-accent-soft px-3 py-1.5 font-medium">
        {threshold === null
          ? 'No band has earned it yet: the AI only suggests, and a person decides every ticket.'
          : `Above this line the AI acts on its own (${percent(threshold)} sure or more). Below it, a person decides.`}
      </td>
    </tr>
  )

  return (
    <section aria-label={`Evidence for ${model}`} className="panel">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 border-b border-line px-3 py-3">
        <h2 className="break-all font-mono">{model}</h2>
        <p className="text-sm text-ink2">
          {reviewed === 0 ? 'No reviewed tickets yet' : `${reviewed} reviewed, people agreed with ${percent(agreement)}`}
        </p>
      </div>
      <table className="w-full text-left">
        <thead className="border-b border-line text-sm text-ink2">
          <tr>
            <th scope="col" className="w-[4.5rem] px-3 py-2 font-medium sm:w-28">
              AI is sure
            </th>
            <th scope="col" className="py-2 pr-4 font-medium sm:px-3">
              <span className="block">People agreed</span>
              <span aria-hidden="true" className="relative mt-1 block h-4 text-xs font-normal tabular-nums">
                <span className="absolute left-0">0%</span>
                <span className="absolute -translate-x-1/2 whitespace-nowrap font-semibold text-ink" style={{ left: percent(stats.target) }}>
                  target {percent(stats.target)}
                </span>
              </span>
            </th>
            <th scope="col" className="hidden w-60 px-3 py-2 font-medium md:table-cell">
              Measured
            </th>
            <th scope="col" className="w-32 px-3 py-2 font-medium sm:w-56">
              Who decides
            </th>
          </tr>
        </thead>
        <tbody>
          {earned === 0 && gate}
          {topDown.map((band, index) => (
            <Fragment key={band.lo}>
              <tr className={index > 0 && index !== earned ? 'border-t border-line' : ''}>
                <th scope="row" className={`${cell} whitespace-nowrap font-medium tabular-nums`}>
                  {Math.round(band.lo * 100)}–{percent(band.hi)}
                </th>
                <td className="relative pr-4 sm:px-3">
                  {/* Spans the row's full height, so the target reads as one line through all bands. */}
                  <div aria-hidden="true" className="absolute inset-y-0 left-0 right-4 sm:inset-x-3">
                    <div className="h-full border-l-[1.5px] border-dashed border-ink2" style={{ marginLeft: percent(stats.target) }} />
                  </div>
                  <Evidence band={band} />
                  <p className="relative mb-2 bg-surface text-xs text-ink2 md:hidden">{measured(band)}</p>
                </td>
                <td className={`${cell} hidden text-sm text-ink2 md:table-cell`}>{measured(band)}</td>
                <td className={`${cell} py-2.5`}>
                  <Verdict band={band} stats={stats} />
                </td>
              </tr>
              {index + 1 === earned && gate}
            </Fragment>
          ))}
        </tbody>
      </table>
      <p className="border-t border-line px-3 py-2.5 text-sm text-ink2">
        The dot is how often people agreed. The bar starts at the lowest true value that fits so few reviews (95% confidence), and
        only that start counts: it has to reach the target, in this band and in every band above it.
      </p>
    </section>
  )
}

const measured = ({ n, agreed, rate, wilson_low: low }) =>
  n === 0 ? 'No reviews' : `${percent(rate)} (${agreed} of ${n}), at least ${percent(low)}`

/** Hidden from screen readers: the same numbers stand beside it as text. */
function Evidence({ band }) {
  const color = band.trusted ? 'bg-good' : 'bg-ink2'
  return (
    <div aria-hidden="true" className="relative h-11">
      <div className="absolute inset-x-0 top-1/2 border-t border-line" />
      {band.n > 0 && (
        <>
          <div
            className={`absolute top-1/2 h-1.5 -translate-y-1/2 rounded-l ${color} opacity-50`}
            style={{ left: `${band.wilson_low * 100}%`, width: `${(band.rate - band.wilson_low) * 100}%` }}
          />
          <div
            className={`absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full ring-2 ring-surface ${color}`}
            style={{ left: `${band.rate * 100}%` }}
          />
        </>
      )}
    </div>
  )
}

function Verdict({ band, stats }) {
  if (band.trusted) {
    return (
      <span className="flex items-start gap-1.5 font-semibold text-good">
        <Check size={16} strokeWidth={3} aria-hidden="true" className="mt-0.5 shrink-0" />
        AI on its own
      </span>
    )
  }
  const more = reviewsNeeded(band, stats)
  return (
    <div>
      <span className="flex items-start gap-1.5 font-medium">
        <UserRound size={15} aria-hidden="true" className="mt-0.5 shrink-0 text-ink2" />
        A person
      </span>
      <span className="block text-sm text-ink2">
        {more === 0
          ? 'Proven, but waits for the band above'
          : stats.target >= 1
            ? 'A target of 100% cannot be proven'
            : `${more} more agreeing ${more === 1 ? 'review' : 'reviews'} needed`}
      </span>
    </div>
  )
}
