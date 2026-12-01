// The databases used most recently, so the sidebar can show a few and keep the rest one click away.

const RECENT_KEY = 'querymind.recentDatabases'
const KEEP = 50

export function loadRecent() {
  try {
    const ids = JSON.parse(localStorage.getItem(RECENT_KEY))
    return Array.isArray(ids) ? ids.filter((id) => typeof id === 'string') : []
  } catch {
    return []
  }
}

// Put `id` first in the list kept in this browser; returns the new list.
export function rememberDatabase(id) {
  const ids = [id, ...loadRecent().filter((other) => other !== id)].slice(0, KEEP)
  localStorage.setItem(RECENT_KEY, JSON.stringify(ids))
  return ids
}

// The databases ordered by last use in this browser, then by their latest chat, then as listed.
export function orderByRecent(databases, recentIds, chats = []) {
  const latestChat = new Map()
  for (const chat of chats) {
    const time = Date.parse(chat.updated_at ?? '') || 0
    if (time > (latestChat.get(chat.database) ?? 0)) latestChat.set(chat.database, time)
  }
  const rank = (db) => {
    const used = recentIds.indexOf(db.id)
    return used >= 0 ? [0, used] : latestChat.has(db.id) ? [1, -latestChat.get(db.id)] : [2, 0]
  }
  return databases
    .map((db, index) => ({ db, index, rank: rank(db) }))
    .sort((a, b) => a.rank[0] - b.rank[0] || a.rank[1] - b.rank[1] || a.index - b.index)
    .map(({ db }) => db)
}
