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
  const { steps, runId, startedAt, ...rest } = turn // progress is not saved
  if (rest.versions) {
    rest.versions = rest.versions.map((v) => ({
      turn: v.turn && compact(v.turn),
      after: v.after && v.after.map(compact),
    }))
  }
  // A question still being answered when the chat was saved reopens as stopped, with Try again.
  if (rest.status === 'loading') return { ...rest, status: 'stopped' }
  if (rest.response?.explanation_pending) rest.response = { ...rest.response, explanation_pending: false }
  const rows = rest.response?.rows
  if (rows && rows.length > STORED_ROWS) {
    rest.response = { ...rest.response, rows: rows.slice(0, STORED_ROWS), truncated: true }
  }
  return rest
}

// A chat as it is saved: its own title (generated or renamed; else its first question), no progress
// steps, at most STORED_ROWS rows per answer.
export const forSaving = (chat) => ({
  ...chat,
  title: chat.title || chatTitle(chat),
  turns: chat.turns.map(compact),
})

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

const DATE_GROUPS = [
  ['Today', 0],
  ['Yesterday', 1],
  ['Previous 7 days', 7],
  ['Previous 30 days', 30],
  ['Older', Infinity],
]

// Chats grouped by when they were last used (calendar days in local time), newest first, with
// pinned chats in their own group on top; empty groups are left out. Chats without a date count
// as the oldest.
export function groupChatsByDate(chats, now = new Date()) {
  const startOfToday = new Date(now.getFullYear(), now.getMonth(), now.getDate())
  const daysAgo = (chat) => {
    const time = Date.parse(chat.updated_at ?? '')
    if (Number.isNaN(time)) return Infinity
    const day = new Date(time)
    const start = new Date(day.getFullYear(), day.getMonth(), day.getDate())
    return Math.max(0, Math.round((startOfToday - start) / 86_400_000))
  }
  const time = (chat) => Date.parse(chat.updated_at ?? '') || -Infinity
  const sorted = [...chats].sort((a, b) => time(b) - time(a))
  const pinned = { label: 'Pinned', chats: sorted.filter((chat) => chat.pinned) }
  const groups = DATE_GROUPS.map(([label]) => ({ label, chats: [] }))
  for (const chat of sorted.filter((c) => !c.pinned)) {
    const days = daysAgo(chat)
    groups[DATE_GROUPS.findIndex(([, max]) => days <= max)].chats.push(chat)
  }
  return [pinned, ...groups].filter((group) => group.chats.length > 0)
}

// Versions of a question, like Claude's "< 1/2 >": an edited or retried turn keeps every version in
// `versions` ({turn, after}: the turn and the turns that followed it); the one on screen has an empty
// slot at `versionIndex`, since it lives in the chat itself.
const withoutVersions = ({ versions, versionIndex, ...turn }) => turn

// Replace turn `i` with `replacement` as a new version; the turns after `i` stay with the old one.
export function newVersion(turns, i, replacement) {
  const current = turns[i]
  const versions = [...(current.versions ?? [{ turn: null, after: null }])]
  versions[current.versionIndex ?? 0] = { turn: withoutVersions(current), after: turns.slice(i + 1) }
  versions.push({ turn: null, after: null })
  return [...turns.slice(0, i), { ...replacement, versions, versionIndex: versions.length - 1 }]
}

// Show version `k` of turn `i`, with the turns that followed it.
export function switchVersion(turns, i, k) {
  const current = turns[i]
  if (!current.versions || k === current.versionIndex || !current.versions[k]?.turn) return turns
  const versions = [...current.versions]
  versions[current.versionIndex] = { turn: withoutVersions(current), after: turns.slice(i + 1) }
  const chosen = versions[k]
  versions[k] = { turn: null, after: null }
  return [...turns.slice(0, i), { ...chosen.turn, versions, versionIndex: k }, ...chosen.after]
}

// The turns up to and including `i`, as a new chat's own copies (without versions).
export function branchTurns(turns, i) {
  return turns.slice(0, i + 1).map((turn) => ({ ...withoutVersions(turn), id: newId() }))
}
