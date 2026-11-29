// Saved chats (kept in this browser) and the conversation history sent with follow-up questions.

const CHATS_KEY = 'querymind.chats'
const ACTIVE_KEY = 'querymind.activeChat'
const MEMORY_KEY = 'querymind.memory'
export const MAX_CHATS = 50
export const STORED_ROWS = 200 // rows kept per saved answer, so browser storage does not fill up
const HISTORY_ROWS = 3

export const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`

export function loadChats() {
  try {
    const chats = JSON.parse(localStorage.getItem(CHATS_KEY)) ?? []
    // A question still loading when the page closed will never finish.
    return chats.map((chat) => ({
      ...chat,
      turns: chat.turns.map((turn) =>
        turn.status === 'loading'
          ? { ...turn, status: 'error', error: 'This question was interrupted. Ask it again.' }
          : turn,
      ),
    }))
  } catch {
    return []
  }
}

function compact(turn) {
  const { steps, ...rest } = turn
  const rows = rest.response?.rows
  if (rows && rows.length > STORED_ROWS) {
    rest.response = { ...rest.response, rows: rows.slice(0, STORED_ROWS), truncated: true }
  }
  return rest
}

export function saveChats(chats) {
  const kept = chats
    .filter((chat) => chat.turns.length > 0)
    .sort((a, b) => b.updatedAt - a.updatedAt)
    .slice(0, MAX_CHATS)
    .map((chat) => ({ ...chat, turns: chat.turns.map(compact) }))
  try {
    localStorage.setItem(CHATS_KEY, JSON.stringify(kept))
  } catch {
    // Storage is full: keep the newest half.
    localStorage.setItem(CHATS_KEY, JSON.stringify(kept.slice(0, Math.ceil(kept.length / 2))))
  }
}

export const loadActiveChat = () => localStorage.getItem(ACTIVE_KEY)
export const saveActiveChat = (id) =>
  id ? localStorage.setItem(ACTIVE_KEY, id) : localStorage.removeItem(ACTIVE_KEY)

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
    .filter((turn) => turn.status === 'answered' || turn.status === 'declined')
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
      }
    })
}
