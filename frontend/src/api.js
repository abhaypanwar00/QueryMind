// Thin client for the QueryMind HTTP API. Every function resolves to parsed JSON or throws an
// Error whose message is the server's explanation.

async function request(path, options = {}) {
  let response
  try {
    response = await fetch(path, {
      headers: { 'Content-Type': 'application/json' },
      ...options,
    })
  } catch {
    throw new Error('Cannot reach the QueryMind server. Is `querymind serve` running?')
  }
  if (response.status === 204) return null
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = body?.detail
    const message = typeof detail === 'string' ? detail : `Request failed (${response.status})`
    throw new Error(message)
  }
  return body
}

export const getHealth = () => request('/api/health')
export const getDatabases = () => request('/api/databases')
export const getSchema = (name) => request(`/api/schema/${encodeURIComponent(name)}`)

export const ask = ({ question, database, clarifications = [] }) =>
  request('/api/ask', {
    method: 'POST',
    body: JSON.stringify({ question, database, clarifications }),
  })

export const sendFeedback = ({ question, sql, database, clarifications = [], rating }) =>
  request('/api/feedback', {
    method: 'POST',
    body: JSON.stringify({ question, sql, database, clarifications, rating }),
  })
