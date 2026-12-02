import { useEffect, useMemo, useRef, useState } from 'react'

import { removeAllChats, removeChat, saveChat, updateChat } from './api.js'
import { chatTitle, forSaving } from './chats.js'

const SAVE_DELAY_MS = 600

// The chats of this account and how they are kept on the server.
//
// `index` lists the saved chats (id, database, title, pinned, shared, updated_at); `loaded` holds
// the chats opened or started in this tab, with their turns. A chat that changes is saved shortly
// afterwards, once it has a question. `onProblem` receives a message when the server refuses.
export function useChats(onProblem) {
  const [index, setIndex] = useState([])
  const [loaded, setLoaded] = useState({})
  const dirty = useRef(new Set()) // chats changed since they were last saved

  // Save changed chats shortly after they change.
  useEffect(() => {
    if (dirty.current.size === 0) return undefined
    const timer = setTimeout(() => {
      const ids = [...dirty.current]
      dirty.current.clear()
      for (const id of ids) {
        const target = loaded[id]
        if (!target || target.turns.length === 0) continue
        const toSave = forSaving(target)
        saveChat(toSave)
          .then(() => {
            setIndex((all) => {
              const pinned = all.find((c) => c.id === id)?.pinned ?? Boolean(target.pinned)
              if (pinned && !all.some((c) => c.id === id)) updateChat(id, { pinned }).catch(() => {})
              const entry = { id, database: toSave.database, title: toSave.title, pinned, updated_at: new Date().toISOString() }
              return [entry, ...all.filter((c) => c.id !== id)]
            })
          })
          .catch((error) => onProblem(`This chat could not be saved: ${error.message}`))
      }
    }, SAVE_DELAY_MS)
    return () => clearTimeout(timer)
  }, [loaded, onProblem])

  const isSaved = (id) => index.some((c) => c.id === id)

  // A chat fetched from the server: kept here, nothing to save.
  const remember = (chat) => setLoaded((all) => ({ ...all, [chat.id]: chat }))

  // A chat made here (a new question, a branch): kept here and saved once it has a question.
  function addChat(chat) {
    dirty.current.add(chat.id)
    remember(chat)
  }

  function changeChat(id, change) {
    dirty.current.add(id)
    setLoaded((all) => (all[id] ? { ...all, [id]: change(all[id]) } : all))
  }

  const updateTurn = (chatId, turnId, patch) =>
    changeChat(chatId, (c) => ({
      ...c,
      turns: c.turns.map((t) => (t.id === turnId ? { ...t, ...patch(t) } : t)),
    }))

  // Delete a chat; true once it is gone.
  async function forget(id) {
    try {
      if (isSaved(id)) await removeChat(id)
    } catch (error) {
      onProblem(error.message)
      return false
    }
    dirty.current.delete(id)
    setIndex((all) => all.filter((c) => c.id !== id))
    setLoaded(({ [id]: _, ...rest }) => rest)
    return true
  }

  // Rename or pin a chat: shown at once, then saved (a chat not saved yet takes it with it).
  function changeChatInfo(id, change) {
    setIndex((all) => all.map((c) => (c.id === id ? { ...c, ...change } : c)))
    setLoaded((all) => (all[id] ? { ...all, [id]: { ...all[id], ...change, renamed: all[id].renamed || 'title' in change } } : all))
    if (isSaved(id)) {
      updateChat(id, change).catch((error) => onProblem(`This chat could not be changed: ${error.message}`))
    }
  }

  // Delete every chat; true once they are gone.
  async function clearAll() {
    try {
      await removeAllChats()
    } catch (error) {
      onProblem(error.message)
      return false
    }
    dirty.current.clear()
    setIndex([])
    setLoaded({})
    return true
  }

  const markShared = (id, shared) => setIndex((all) => all.map((c) => (c.id === id ? { ...c, shared } : c)))

  // Forget the chats about a deleted database (the server deleted them with it); returns their ids.
  function dropChatsFor(databaseId) {
    const gone = new Set(index.filter((c) => c.database === databaseId).map((c) => c.id))
    Object.values(loaded).forEach((c) => c.database === databaseId && gone.add(c.id))
    gone.forEach((id) => dirty.current.delete(id))
    setIndex((all) => all.filter((c) => !gone.has(c.id)))
    setLoaded((all) => Object.fromEntries(Object.entries(all).filter(([id]) => !gone.has(id))))
    return gone
  }

  // Every chat for the sidebar: ones started here and not saved yet first, then the saved ones,
  // with the titles of loaded chats as they are now.
  const chats = useMemo(() => {
    const titled = (c) => c.title || chatTitle(c)
    const listed = index.map((c) => (loaded[c.id] ? { ...c, title: titled(loaded[c.id]) } : c))
    const fresh = Object.values(loaded)
      .filter((c) => !index.some((i) => i.id === c.id))
      .map((c) => ({ id: c.id, database: c.database, title: titled(c), pinned: Boolean(c.pinned), updated_at: new Date().toISOString() }))
    return [...fresh, ...listed]
  }, [index, loaded])

  return {
    index,
    setIndex,
    loaded,
    chats,
    isSaved,
    remember,
    addChat,
    changeChat,
    updateTurn,
    forget,
    changeChatInfo,
    clearAll,
    markShared,
    dropChatsFor,
  }
}
