import { useState } from 'react'
import { dateTime, PRIORITIES, STATUSES, TYPES } from '../lib/format'
import { useBusy, useLoad } from '../lib/hooks'
import api from '../services/api'
import { Deadline, Select, Status } from './ui'

const Facts = ({ facts }) => (
  <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5 text-sm">
    {facts.map(([name, value]) => (
      <div key={name} className="contents">
        <dt className="text-ink2">{name}</dt>
        <dd className="break-words text-right">{value}</dd>
      </div>
    ))}
  </dl>
)

const Panel = ({ children }) => (
  <section aria-labelledby="facts-heading" className="panel space-y-3 p-4">
    <h2 id="facts-heading">Details</h2>
    {children}
  </section>
)

export const CustomerFacts = ({ ticket }) => (
  <Panel>
    <Facts
      facts={[
        ['Status', <Status key="status" value={ticket.status} />],
        ['Filed', dateTime(ticket.created_at)],
        ['Handled by', ticket.assigned_to_name ?? 'Waiting for an agent'],
      ]}
    />
  </Panel>
)

export function StaffFacts({ ticket, canEdit, onSave }) {
  const { data: staff } = useLoad(api.staff)
  const [edits, setEdits] = useState({})
  const [busy, run] = useBusy()

  const current = {
    status: ticket.status,
    priority: ticket.priority,
    ticket_type: ticket.ticket_type ?? '',
    assigned_to: ticket.assigned_to ?? '',
  }
  const changes = Object.entries(edits).filter(([name, value]) => value !== current[name])
  const field = (name) => ({
    name,
    value: edits[name] ?? current[name],
    onChange: (event) => setEdits({ ...edits, [name]: event.target.value }),
  })
  const people = {
    // The current owner may be missing from the list: a deactivated account, or the list is still loading.
    ...(ticket.assigned_to && { [ticket.assigned_to]: ticket.assigned_to_name ?? 'Former staff' }),
    ...Object.fromEntries((staff ?? []).map((person) => [person.id, `${person.name} (${person.open_tickets} open)`])),
  }

  const submit = (event) => {
    event.preventDefault()
    run(async () => {
      const body = Object.fromEntries(changes.map(([name, value]) => [name, value || null]))
      if (await onSave(body, 'Changes saved')) setEdits({})
    })
  }

  return (
    <Panel>
      <form onSubmit={submit}>
        <fieldset disabled={!canEdit} className="grid grid-cols-2 gap-3">
          <legend className="sr-only">Change details</legend>
          <div className="col-span-2">
            <Select label="Status" options={STATUSES} {...field('status')} />
          </div>
          <Select label="Priority" options={PRIORITIES} {...field('priority')} />
          <Select label="Type" options={TYPES} empty={ticket.ticket_type ? undefined : 'Not set'} {...field('ticket_type')} />
          <div className="col-span-2">
            <Select label="Assignee" options={people} empty="Nobody" {...field('assigned_to')} />
          </div>
        </fieldset>
        {changes.length > 0 && (
          <button type="submit" disabled={busy} className="btn btn-primary mt-3 w-full">
            {busy ? 'Saving…' : 'Save changes'}
          </button>
        )}
        {!canEdit && (
          <p className="mt-3 text-sm text-ink2">
            Only {ticket.assigned_to_name ?? 'the assignee'} or an admin can change this ticket. You can still add a note.
          </p>
        )}
      </form>
      <Facts
        facts={[
          ['Customer', ticket.created_by_name ?? 'Unknown'],
          ['Filed', dateTime(ticket.created_at)],
          ['Deadline', <Deadline key="deadline" ticket={ticket} />],
          ['First reply', ticket.first_response_at ? dateTime(ticket.first_response_at) : 'Not yet'],
          ...(ticket.resolved_at ? [['Resolved', dateTime(ticket.resolved_at)]] : []),
        ]}
      />
    </Panel>
  )
}
