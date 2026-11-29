// Thin client for the QueryMind HTTP API. Every function resolves to parsed data or throws an
// Error whose message is the server's explanation.

const UNREACHABLE = 'Cannot reach the QueryMind server. Is `querymind serve` running?'

async function send(path, options = {}) {
  try {
    return await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...options })
  } catch {
    throw new Error(UNREACHABLE)
  }
}

async function failure(response) {
  const body = await response.json().catch(() => null)
  const detail = body?.detail
  return new Error(typeof detail === 'string' ? detail : `Request failed (${response.status})`)
}

async function request(path, options) {
  const response = await send(path, options)
  if (!response.ok) throw await failure(response)
  return response.status === 204 ? null : response.json()
}

const post = (body) => ({ method: 'POST', body: JSON.stringify(body) })

export const getHealth = () => request('/api/health')
export const getDatabases = () => request('/api/databases')
export const getSchema = (name) => request(`/api/schema/${encodeURIComponent(name)}`)

export const ask = ({ question, database, clarifications = [] }) =>
  request('/api/ask', post({ question, database, clarifications }))

export const sendFeedback = ({ question, sql, database, clarifications = [], rating }) =>
  request('/api/feedback', post({ question, sql, database, clarifications, rating }))

function parseEvent(block) {
  const event = { type: 'message', data: '' }
  for (const line of block.split('\n')) {
    if (line.startsWith('event: ')) event.type = line.slice(7)
    else if (line.startsWith('data: ')) event.data += line.slice(6)
  }
  return { type: event.type, data: event.data ? JSON.parse(event.data) : null }
}

// Ask with live progress: `onStep` receives each step ({step, label, attempt}) as it starts, and the
// promise resolves to the same answer /api/ask returns.
export async function askStream({ question, database, clarifications = [], history = [] }, onStep) {
  const response = await send('/api/ask/stream', post({ question, database, clarifications, history }))
  if (!response.ok) throw await failure(response)
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (value) buffer += decoder.decode(value, { stream: true })
    let end
    while ((end = buffer.indexOf('\n\n')) >= 0) {
      const event = parseEvent(buffer.slice(0, end))
      buffer = buffer.slice(end + 2)
      if (event.type === 'step') onStep?.(event.data)
      else if (event.type === 'result') return event.data
      else if (event.type === 'error') throw new Error(event.data.detail)
    }
    if (done) throw new Error('The answer stopped arriving. Please try again.')
  }
}

// Download the full result of `sql` as a CSV file.
export async function downloadCsv({ sql, database }) {
  const response = await send('/api/export', post({ sql, database }))
  if (!response.ok) throw await failure(response)
  const url = URL.createObjectURL(await response.blob())
  const link = Object.assign(document.createElement('a'), {
    href: url,
    download: `${database ?? 'querymind'}-result.csv`,
  })
  document.body.append(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}
