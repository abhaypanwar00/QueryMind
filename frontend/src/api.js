// Thin client for the QueryMind HTTP API. Every function resolves to parsed data or throws an
// Error whose message is the server's explanation.

const UNREACHABLE = 'Cannot reach the QueryMind server. Is `querymind serve` running?'

// The person's own model and key, when they added one in Settings. Sent only as request headers
// (never in a URL or body), so it does not end up in server logs.
let ownKey = null
export function setOwnKey(settings) {
  ownKey = settings?.key && settings?.model ? settings : null
}

function keyHeaders() {
  return ownKey
    ? { 'X-QueryMind-Key': ownKey.key, 'X-QueryMind-Model': `${ownKey.provider}:${ownKey.model}` }
    : {}
}

// An error from the network rather than the server (`dropped`): asking again may well work.
const dropped = (message, cause) => Object.assign(new Error(message, { cause }), { dropped: true })

async function send(path, options = {}) {
  try {
    return await fetch(path, {
      ...options,
      headers: { 'Content-Type': 'application/json', ...keyHeaders(), ...options.headers },
    })
  } catch (error) {
    if (error?.name === 'AbortError') throw error // stopped on purpose, not unreachable
    throw dropped(UNREACHABLE, error)
  }
}

async function failure(response) {
  const body = await response.json().catch(() => null)
  const detail = body?.detail
  if (typeof detail === 'string') return new Error(detail)
  if (Array.isArray(detail) && detail[0]?.msg) return new Error(detail.map((d) => d.msg).join('; '))
  return new Error(`Request failed (${response.status})`)
}

async function request(path, options) {
  const response = await send(path, options)
  if (!response.ok) throw await failure(response)
  return response.status === 204 ? null : response.json()
}

const post = (body) => ({ method: 'POST', body: JSON.stringify(body) })

export const getHealth = () => request('/api/health')
export const getMe = () => request('/api/me')
export const getProviders = () => request('/api/providers')
export const signOut = () => request('/auth/logout', { method: 'POST', body: '{}' })
export const deleteAccount = () => request('/api/account', { method: 'DELETE' })
// How the account signs in, since when, and its databases, storage and free questions left.
export const getAccount = () => request('/api/account')

// Check a key by listing the models it can use. The key is sent only for this request.
export const listModels = (provider, key) =>
  request('/api/models', { ...post({ provider }), headers: { 'X-QueryMind-Key': key } })

export const listChats = () => request('/api/chats')
export const getChat = (id) => request(`/api/chats/${encodeURIComponent(id)}`)
export const saveChat = ({ id, database, title, turns }) =>
  request(`/api/chats/${encodeURIComponent(id)}`, {
    method: 'PUT',
    body: JSON.stringify({ database, title, turns }),
  })
export const removeChat = (id) => request(`/api/chats/${encodeURIComponent(id)}`, { method: 'DELETE' })
// Every chat with its turns (to download them all), and deleting them all.
export const exportChats = () => request('/api/chats/export')
export const removeAllChats = () => request('/api/chats', { method: 'DELETE' })
export const shareChat = (id) => request(`/api/chats/${encodeURIComponent(id)}/share`, post({}))
export const unshareChat = (id) => request(`/api/chats/${encodeURIComponent(id)}/share`, { method: 'DELETE' })
export const getShared = (token) => request(`/api/shared/${encodeURIComponent(token)}`)
// Rename ({title}) or pin ({pinned}) a chat without moving it in the list.
export const updateChat = (id, change) =>
  request(`/api/chats/${encodeURIComponent(id)}`, { method: 'PATCH', body: JSON.stringify(change) })
export const getDatabases = () => request('/api/databases')
// Saved choices: what an ambiguous term means for you in a database (all databases when none given).
export const listChoices = (database) =>
  request(database ? `/api/choices?database=${encodeURIComponent(database)}` : '/api/choices')
export const saveChoice = ({ database, term, choice }) => request('/api/choices', post({ database, term, choice }))
export const forgetChoice = (id) => request(`/api/choices/${encodeURIComponent(id)}`, { method: 'DELETE' })
export const getSchema = (id) => request(`/api/schema/${encodeURIComponent(id)}`)

// Upload files as a new database: one SQLite file, or CSV/TSV/Excel files (one table each).
export async function uploadDatabase(files, name = '') {
  const form = new FormData()
  for (const file of files) form.append('files', file, file.name)
  form.append('name', name)
  let response
  try {
    // No Content-Type header: the browser adds the multipart boundary itself.
    response = await fetch('/api/databases', { method: 'POST', body: form, headers: keyHeaders() })
  } catch {
    throw new Error(UNREACHABLE)
  }
  if (!response.ok) throw await failure(response)
  return response.json()
}

const databasePath = (id) => `/api/databases/${encodeURIComponent(id)}`
export const renameDatabase = (id, name) =>
  request(databasePath(id), { method: 'PATCH', body: JSON.stringify({ name }) })
export const deleteDatabase = (id) => request(databasePath(id), { method: 'DELETE' })
export const getNotes = (id) => request(`${databasePath(id)}/notes`)
export const saveNotes = (id, notes) =>
  request(`${databasePath(id)}/notes`, { method: 'PUT', body: JSON.stringify(notes) })
// `rename`: the model also names the database (for an upload nobody named).
export const describeDatabase = (id, { rename = false } = {}) => request(`${databasePath(id)}/describe`, post({ rename }))

// Live MySQL and PostgreSQL databases. The password is sent only to test or save a connection and
// is never sent back.
export const testConnection = (form) => request('/api/databases/connect/test', post(form))
export const connectDatabase = (form) => request('/api/databases/connect', post(form))
export const getConnection = (id) => request(`${databasePath(id)}/connection`)
// Check changed details of a saved connection; an empty password means the saved one.
export const testSavedConnection = (id, form) => request(`${databasePath(id)}/connection/test`, post(form))
export const updateConnection = (id, form) =>
  request(`${databasePath(id)}/connection`, { method: 'PUT', body: JSON.stringify(form) })
export const refreshDatabase = (id) => request(`${databasePath(id)}/refresh`, post({}))

export const ask = ({ question, database, clarifications = [] }) =>
  request('/api/ask', post({ question, database, clarifications }))


function parseEvent(block) {
  const event = { type: 'message', data: '' }
  for (const line of block.split('\n')) {
    if (line.startsWith('event: ')) event.type = line.slice(7)
    else if (line.startsWith('data: ')) event.data += line.slice(6)
  }
  return { type: event.type, data: event.data ? JSON.parse(event.data) : null }
}

// Ask with live progress: `onStep` receives each step ({step, label, attempt}) as it starts, and the
// promise resolves to the same answer /api/ask returns. The answer comes first (`onResult`); when
// its explanation follows separately, `onExplanation` receives it. With `title`, a short title for
// the chat follows (`onTitle`). The promise resolves when the stream ends. A connection that drops
// rejects with an error marked `dropped`.
export async function askStream(
  { question, database, clarifications = [], history = [], title = false },
  onStep,
  { onResult, onExplanation, onTitle, signal } = {},
) {
  const body = { question, database, clarifications, history, ...(title ? { title: true } : {}) }
  const response = await send('/api/ask/stream', { ...post(body), signal })
  if (!response.ok) throw await failure(response)
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let result = null
  let explanation = null
  const finished = () =>
    result.explanation_pending
      ? { ...result, ...(explanation ? { explanation } : {}), explanation_pending: false }
      : result
  for (;;) {
    let chunk
    try {
      chunk = await reader.read()
    } catch (error) {
      if (signal?.aborted) throw new DOMException('Stopped.', 'AbortError')
      throw dropped('The connection to QueryMind was lost. Try again.', error)
    }
    const { value, done } = chunk
    if (value) buffer += decoder.decode(value, { stream: true })
    let end
    while ((end = buffer.indexOf('\n\n')) >= 0) {
      const event = parseEvent(buffer.slice(0, end))
      buffer = buffer.slice(end + 2)
      if (event.type === 'step') onStep?.(event.data)
      else if (event.type === 'result') {
        result = event.data
        onResult?.(result)
      } else if (event.type === 'explanation') {
        explanation = event.data
        onExplanation?.(explanation)
      } else if (event.type === 'title') {
        onTitle?.(event.data.title)
      } else if (event.type === 'error') {
        if (result) return finished() // the answer is already shown; only its extras are missing
        throw new Error(event.data.detail)
      }
    }
    if (done) {
      if (result) return finished()
      throw dropped('The answer stopped arriving. Please try again.')
    }
  }
}

// Download the full result of `sql` as a CSV file.
// After "Retry": one clarifying question whose choices are changes to the answer.
export const refineAnswer = (answer) => request('/api/refine', post(answer))
// Up to three questions to ask next about an answer.
export const suggestFollowUps = (answer) => request('/api/follow-ups', post(answer))

// Download the full result of `sql` as a file: csv, xlsx, json or sqlite. The server names it after
// the question (`title`).
export async function downloadResult({ sql, database, format = 'csv', title }) {
  const response = await send('/api/export', post({ sql, database, format, ...(title ? { title } : {}) }))
  if (!response.ok) throw await failure(response)
  const named = response.headers.get('Content-Disposition')?.match(/filename="([^"]+)"/)?.[1]
  saveFile(await response.blob(), named ?? `${database ?? 'querymind'}-result.${format}`)
}

// Hand `blob` to the browser as a download called `name`.
export function saveFile(blob, name) {
  const url = URL.createObjectURL(blob)
  const link = Object.assign(document.createElement('a'), { href: url, download: name })
  document.body.append(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}
