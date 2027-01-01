import { useState } from 'react'
import { explainBand, percent } from '../lib/calibration'
import { PRIORITIES, TYPES } from '../lib/format'
import { useBusy, useLoad } from '../lib/hooks'
import api from '../services/api'
import { Priority, Select } from './ui'

export default function AiPanel({ ticket, canEdit, onReview }) {
  const { triage } = ticket
  const pending = triage?.review?.state === 'pending'
  return (
    <section aria-labelledby="ai-heading" className="panel p-4">
      <h2 id="ai-heading">AI triage</h2>
      <div className="mt-2 space-y-3">
        {!triage ? (
          <p className="text-ink2">This ticket is older than AI triage. Set its details below.</p>
        ) : triage.state === 'queued' || triage.state === 'running' ? (
          <p role="status" className="text-ink2">
            Reading the ticket… This page updates by itself.
          </p>
        ) : triage.suggestion ? (
          <Suggestion triage={triage} />
        ) : (
          <p className="text-ink2">
            {triage.state === 'failed'
              ? 'The AI could not triage this ticket. Set its priority and type yourself.'
              : 'A person handled this ticket before the AI finished.'}
          </p>
        )}
        {canEdit && pending && <ReviewForm ticket={ticket} onReview={onReview} />}
        {canEdit && triage?.decision === 'auto' && !triage.review && (
          <details>
            <summary className="cursor-pointer font-medium text-accent">Is this wrong? Correct it</summary>
            <div className="mt-3">
              <ReviewForm ticket={ticket} onReview={onReview} />
            </div>
          </details>
        )}
      </div>
    </section>
  )
}

function Suggestion({ triage }) {
  const { suggestion, confidence, decision, review, model, latency_ms: latency } = triage
  const { data: stats, error } = useLoad(api.aiStats)
  const auto = decision === 'auto'
  const suspicious = review?.reason === 'suspicious'
  return (
    <>
      <div className="flex items-baseline justify-between gap-3">
        <p className="flex flex-wrap gap-x-4 text-md font-semibold">
          <Priority value={suggestion.priority} />
          {TYPES[suggestion.ticket_type]}
        </p>
        <p className="whitespace-nowrap text-sm text-ink2">
          <span className="num text-md text-ink">{percent(confidence)}</span> sure
        </p>
      </div>
      {suggestion.notes && <p className="whitespace-pre-wrap break-words">{suggestion.notes}</p>}
      {suggestion.required_skills.length > 0 && (
        <p className="text-sm text-ink2">Skills: {suggestion.required_skills.join(', ')}</p>
      )}
      <div className={`border-l-4 pl-3 ${auto ? 'border-good' : 'border-warn'}`}>
        <p className="font-semibold">{auto ? 'Applied automatically' : 'Not applied automatically'}</p>
        <p className="text-sm text-ink2">
          {suspicious
            ? 'The text of this ticket tries to give the AI instructions, so a person decides.'
            : stats
              ? explainBand(stats, triage)
              : error
                ? 'The evidence could not be loaded. Reload the page to see it.'
                : 'Loading the evidence…'}
          {review?.reason === 'audit' && ' It was also picked at random for a spot check by a person.'}
        </p>
      </div>
      {review?.state === 'done' && (
        <p className="font-medium">
          {review.agreed === null
            ? 'Reviewed by a person.'
            : review.agreed
              ? 'Reviewed: a person agreed with the AI.'
              : 'Reviewed: a person corrected the AI.'}
        </p>
      )}
      <p className="break-words text-xs text-ink2">
        {model}, {latency} ms
      </p>
    </>
  )
}

/** Starts at the AI's answer: one click confirms it, a changed field makes it a correction. */
function ReviewForm({ ticket, onReview }) {
  const { suggestion } = ticket.triage
  const [priority, setPriority] = useState(suggestion?.priority ?? ticket.priority)
  const [type, setType] = useState(suggestion?.ticket_type ?? ticket.ticket_type ?? '')
  const [busy, run] = useBusy()
  const agrees = priority === suggestion?.priority && type === suggestion?.ticket_type

  const submit = (event) => {
    event.preventDefault()
    run(() => onReview({ priority, ticket_type: type }))
  }

  return (
    <form onSubmit={submit} aria-label="Review the AI" className="space-y-3 border-t border-line pt-3">
      <div className="grid grid-cols-2 gap-3">
        <Select label="Final priority" options={PRIORITIES} value={priority} onChange={(event) => setPriority(event.target.value)} />
        <Select
          label="Final type"
          options={TYPES}
          empty={suggestion ? undefined : 'Choose'}
          required
          value={type}
          onChange={(event) => setType(event.target.value)}
        />
      </div>
      <button type="submit" disabled={busy} className="btn btn-primary w-full">
        {busy ? 'Saving…' : agrees ? 'Confirm the AI' : suggestion ? 'Save correction' : 'Save review'}
      </button>
      {!ticket.assigned_to && (
        <p className="text-sm text-ink2">
          This also assigns the ticket to the best match by skill. To keep it, use Assign to me first.
        </p>
      )}
    </form>
  )
}
