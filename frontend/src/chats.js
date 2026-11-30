// Saved chats (kept in this browser) and the conversation history sent with follow-up questions.

const CHATS_KEY = 'querymind.chats'
const ACTIVE_KEY = 'querymind.activeChat'
const MEMORY_KEY = 'querymind.memory'
export const STORED_ROWS = 200 // rows kept per saved answer, so saved chats stay small
const HISTORY_ROWS = 3

export const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`

// Chats saved in this browser before they were kept on the server. Returned once, then cleared.
export function takeLegacyChats() {
  try {
    const chats = JSON.parse(localStorage.getItem(CHATS_KEY)) ?? []
    return chats.filter((chat) => chat.turns?.length > 0)
  } catch {
    return []
  } finally {
    localStorage.removeItem(CHATS_KEY)
    localStorage.removeItem(ACTIVE_KEY)
  }
}

function compact(turn) {
  const { steps, ...rest } = turn
  if (rest.status === 'loading') {
    return { ...rest, status: 'error', error: 'This question was interrupted. Ask it again.' }
  }
  if (rest.response?.explanation_pending) rest.response = { ...rest.response, explanation_pending: false }
  const rows = rest.response?.rows
  if (rows && rows.length > STORED_ROWS) {
    rest.response = { ...rest.response, rows: rows.slice(0, STORED_ROWS), truncated: true }
  }
  return rest
}

// A chat as it is saved: no progress steps, at most STORED_ROWS rows per answer.
export const forSaving = (chat) => ({ ...chat, title: chatTitle(chat), turns: chat.turns.map(compact) })

export function loadMemory() {
  const value = Number.parseInt(localStorage.getItem(MEMORY_KEY), 10)
  return Number.isNaN(value) ? null : value
}
export const saveMemory = (turns) =>
  turns === null ? localStorage.removeItem(MEMORY_KEY) : localStorage.setItem(MEMORY_KEY, String(turns))

export const chatTitle = (chat) => chat.turns[0]?.question ?? 'New chat'

// The question as QueryMind understood it, with any clarifications the user gave.
function understood(turn) {
  const question = turn.response?.interpreted_question ?? turn.question
  return turn.clarifications.length ? `${question} (${turn.clarifications.join('; ')})` : question
}

// The last `size` finished questions of a chat, in the form the API expects.
export function buildHistory(turns, size) {
  if (size <= 0) return []
  return turns
    .filter((turn) => ['answered', 'declined', 'explained', 'clarify'].includes(turn.status))
    .slice(-size)
    .map((turn) => {
      const response = turn.response ?? {}
      return {
        question: understood(turn).slice(0, 2000),
        sql: response.sql?.slice(0, 20000) ?? null,
        columns: (response.columns ?? []).slice(0, 100),
        rows: (response.rows ?? []).slice(0, HISTORY_ROWS),
        row_count: response.row_count ?? 0,
        summary: (response.explanation?.summary ?? response.message ?? '').slice(0, 2000),
        assumptions: (response.explanation?.assumptions ?? []).slice(0, 10).map((a) => a.slice(0, 300)),
        // Including choices the answer carried over from an earlier one ("gross revenue").
        clarifications: (response.clarifications?.length ? response.clarifications : turn.clarifications)
          .slice(0, 5)
          .map((c) => c.slice(0, 300)),
        // A question QueryMind asked back: a reply typed in the box may be its answer.
        asked: turn.status === 'clarify' ? (response.clarification?.question ?? '').slice(0, 1000) : '',
      }
    })
}
