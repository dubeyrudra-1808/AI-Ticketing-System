import { useState } from 'react'
import { RotateCw } from 'lucide-react'
import { ErrorState } from '../components/ErrorState'
import { Loading, Page, Select } from '../components/ui'
import { useAuth } from '../context/AuthContext'
import { useNotification } from '../context/NotificationContext'
import { ROLES } from '../lib/format'
import { useBusy, useLoad } from '../lib/hooks'
import api from '../services/api'

export default function AdminPage() {
  const { config } = useAuth()
  const notify = useNotification()
  const { data: users, error, reload, setData } = useLoad(api.users)
  const [busy, run] = useBusy()

  const rerun = () =>
    run(async () => {
      try {
        const { requeued } = await api.rerunFailedTriage()
        notify(
          requeued === 0
            ? 'No failed triage found. Nothing to run again.'
            : `${requeued} ${requeued === 1 ? 'ticket' : 'tickets'} queued for triage again`,
        )
      } catch (failure) {
        notify(failure.message, 'error')
      }
    })

  const save = async (user, changes) => {
    try {
      const saved = await api.updateUser(user.id, changes)
      setData(users.map((other) => (other.id === saved.id ? saved : other)))
      notify(`${saved.full_name || saved.username} saved`)
    } catch (failure) {
      notify(failure.message, 'error')
    }
  }

  return (
    <Page
      title="Admin"
      actions={
        <button type="button" className="btn" disabled={busy} onClick={rerun}>
          <RotateCw size={15} aria-hidden="true" />
          {busy ? 'Queueing…' : 'Re-run failed triage'}
        </button>
      }
    >
      <h2>People</h2>
      <p className="mb-3 mt-1 text-ink2">
        Tickets go to the agent whose skills match best. Skills are separated by commas.
      </p>
      {config.demo_mode && (
        <p className="mb-3 rounded border border-note-line bg-note p-3">
          People cannot be changed in the demo, because everyone who tries it shares these accounts. On your own installation this
          form works.
        </p>
      )}
      {error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : !users ? (
        <Loading>Loading people…</Loading>
      ) : (
        <ul className="panel divide-y divide-line">
          {users.map((user) => (
            <UserRow key={user.id} user={user} locked={config.demo_mode} onSave={(changes) => save(user, changes)} />
          ))}
        </ul>
      )}
    </Page>
  )
}

function UserRow({ user, locked, onSave }) {
  const isSelf = useAuth().user.id === user.id
  const [role, setRole] = useState(user.role)
  const [skills, setSkills] = useState(user.skills.join(', '))
  const [active, setActive] = useState(user.is_active)
  const [busy, run] = useBusy()

  const skillList = skills.split(',').map((skill) => skill.trim()).filter(Boolean)
  const changed = role !== user.role || active !== user.is_active || skillList.join() !== user.skills.join()

  const submit = (event) => {
    event.preventDefault()
    run(() => onSave({ role, skills: skillList, is_active: active }))
  }

  const name = user.full_name || user.username
  return (
    <li>
      <form onSubmit={submit} aria-label={name}>
        <fieldset
          disabled={locked}
          className="grid grid-cols-2 items-end gap-3 p-3 md:grid-cols-[minmax(0,1.5fr)_8rem_minmax(0,2fr)_6rem_5rem]"
        >
          <div className="col-span-2 min-w-0 self-center md:col-span-1">
            <p className="truncate font-medium">
              {name}
              {isSelf && <span className="font-normal text-ink2"> (you)</span>}
            </p>
            <p className="truncate text-sm text-ink2">{user.email}</p>
          </div>
          <Select label="Role" options={ROLES} value={role} onChange={(event) => setRole(event.target.value)} disabled={isSelf} />
          <label className="col-span-2 row-start-3 md:col-span-1 md:row-start-auto">
            <span className="label">Skills</span>
            <input value={skills} onChange={(event) => setSkills(event.target.value)} className="input" />
          </label>
          <label className="flex min-h-9 items-center gap-2">
            <input type="checkbox" checked={active} onChange={(event) => setActive(event.target.checked)} disabled={isSelf} />
            Active
          </label>
          <button type="submit" disabled={!changed || busy} className="btn">
            {busy ? 'Saving…' : 'Save'}
          </button>
        </fieldset>
      </form>
    </li>
  )
}
