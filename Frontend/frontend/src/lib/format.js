export const STATUSES = { open: 'Open', in_progress: 'In progress', resolved: 'Resolved', closed: 'Closed' }
export const PRIORITIES = { urgent: 'Urgent', high: 'High', medium: 'Medium', low: 'Low' }
export const TYPES = { bug: 'Bug', feature: 'Feature', support: 'Support', technical: 'Technical', other: 'Other' }
export const ROLES = { user: 'Customer', moderator: 'Agent', admin: 'Admin' }

export const isActive = (ticket) => ticket.status === 'open' || ticket.status === 'in_progress'

const dateTimeFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })
export const dateTime = (iso) => dateTimeFormat.format(new Date(iso))

/** "3d 4h", "2h 14m", "9m": the two largest units. */
export function duration(ms) {
  const minutes = Math.floor(ms / 60_000)
  const hours = Math.floor(minutes / 60)
  const days = Math.floor(hours / 24)
  if (days) return `${days}d ${hours % 24}h`
  if (hours) return `${hours}h ${minutes % 60}m`
  return `${minutes}m`
}

/** "high, bug": how an AI suggestion or a review reads inside a sentence. */
export const verdict = ({ priority, ticket_type: type }) =>
  [PRIORITIES[priority], TYPES[type]].filter(Boolean).join(', ').toLowerCase()

/** AI drafts carry notes for the agent: a "[Draft: ...]" line and "[#12]" source markers. Customers get neither. */
export const withoutDraftNotes = (text) => text.replace(/^\[Draft: .*\]\s*/gm, '').replace(/ ?\[#\d+\]/g, '')
