// Empty or unset = same origin: the Vite proxy in development, nginx in the Docker image.
const BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '')
const TOKEN_KEY = 'authToken'

let token = localStorage.getItem(TOKEN_KEY)
let onExpired = () => {}

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

function errorText(detail, status) {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map(({ loc, msg }) => `${String(loc.at(-1)).replaceAll('_', ' ')}: ${msg}`).join('. ')
  }
  return `The server could not answer (error ${status}). Try again in a minute.`
}

async function request(path, { method = 'GET', body, query } = {}) {
  const sentToken = token
  const search = query ? `?${new URLSearchParams(Object.entries(query).filter(([, value]) => value))}` : ''
  let response
  try {
    response = await fetch(`${BASE_URL}/api${path}${search}`, {
      method,
      headers: {
        ...(body && { 'Content-Type': 'application/json' }),
        ...(sentToken && { Authorization: `Bearer ${sentToken}` }),
      },
      body: body && JSON.stringify(body),
    })
  } catch {
    throw new ApiError('Cannot reach the server. Check your connection and try again.', 0)
  }
  const data = await response.json().catch(() => null)
  if (response.ok && data !== null) return data
  // Compare tokens: a slow answer to an old session must not end the new one.
  if (response.status === 401 && sentToken && sentToken === token) {
    api.setToken(null)
    onExpired()
  }
  throw new ApiError(errorText(data?.detail, response.status), response.status)
}

const api = {
  hasToken: () => token !== null,
  setToken(next) {
    token = next
    if (next) localStorage.setItem(TOKEN_KEY, next)
    else localStorage.removeItem(TOKEN_KEY)
  },
  onExpired(callback) {
    onExpired = callback
  },

  config: () => request('/config'),
  me: () => request('/auth/me'),
  login: (body) => request('/auth/login', { method: 'POST', body }),
  signup: (body) => request('/auth/signup', { method: 'POST', body }),
  demoLogin: (role) => request('/auth/demo', { method: 'POST', body: { role } }),

  changePassword: (body) => request('/auth/change-password', { method: 'POST', body }),
  forgotPassword: (body) => request('/auth/forgot-password', { method: 'POST', body }),
  resetPassword: (body) => request('/auth/reset-password', { method: 'POST', body }),

  tickets: (query) => request('/tickets', { query }),
  ticket: (id) => request(`/tickets/${id}`),
  createTicket: (body) => request('/tickets', { method: 'POST', body }),
  updateTicket: (id, body) => request(`/tickets/${id}`, { method: 'PATCH', body }),
  addComment: (id, body) => request(`/tickets/${id}/comments`, { method: 'POST', body }),
  reviewTicket: (id, body) => request(`/tickets/${id}/review`, { method: 'POST', body }),
  similarTickets: (id) => request(`/tickets/${id}/similar`),
  draftReply: (id) => request(`/tickets/${id}/draft-reply`, { method: 'POST' }),

  staff: () => request('/staff'),
  overview: () => request('/stats/overview'),
  aiStats: () => request('/stats/ai'),
  users: () => request('/admin/users'),
  updateUser: (id, body) => request(`/admin/users/${id}`, { method: 'PATCH', body }),
  rerunFailedTriage: () => request('/admin/rerun-ai', { method: 'POST' }),
}

export default api
