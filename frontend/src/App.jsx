import { useEffect, useMemo, useRef, useState } from 'react'

import {
  askStream,
  deleteAccount,
  exportChats,
  deleteDatabase,
  describeDatabase,
  getChat,
  getDatabases,
  getHealth,
  getMe,
  getNotes,
  getProviders,
  getSchema,
  listChats,
  refreshDatabase,
  removeAllChats,
  removeChat,
  renameDatabase,
  saveChat,
  saveFile,
  saveNotes,
  setOwnKey,
  shareChat,
  signOut,
  unshareChat,
  updateChat,
} from './api.js'
import {
  branchTurns,
  buildHistory,
  chatTitle,
  forSaving,
  loadMemory,
  newId,
  newVersion,
  saveMemory,
  switchVersion,
  takeLegacyChats,
} from './chats.js'
import AddDatabase from './components/AddDatabase.jsx'
import Composer from './components/Composer.jsx'
import { copyText } from './clipboard.js'
import ConfirmDialog from './components/ConfirmDialog.jsx'
import { PrintResult, PrintSheet } from './components/Print.jsx'
import { chatFileName, chatMarkdown, chatsMarkdown } from './exportChat.js'
import ConnectionWindow from './components/ConnectionWindow.jsx'
import Icon from './components/Icon.jsx'
import SchemaWindow from './components/SchemaWindow.jsx'
import Settings from './components/Settings.jsx'
import Sidebar, { databaseDetail } from './components/Sidebar.jsx'
import SharedChat from './components/SharedChat.jsx'
import SignIn from './components/SignIn.jsx'
import { ChatPlaceholder } from './components/Shimmer.jsx'
import StartScreen from './components/StartScreen.jsx'
import Turn from './components/Turn.jsx'
import { loadOwnKey, saveOwnKey } from './ownKey.js'
import { loadRecent, orderByRecent, rememberDatabase } from './recent.js'
import { useTheme } from './theme.js'

const ACTIVE_KEY = 'querymind.openChat'
const SAVE_DELAY_MS = 600

const typing = (target) =>
  target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))

// An icon button in the header, with a tooltip; `label` is its name for screen readers too.
// `busy`: a small spinner in place of the icon while its action is under way.
function HeaderButton({ icon, label, onClick, pressed, busy = false }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={busy}
      aria-label={label}
      aria-pressed={pressed}
      aria-busy={busy || undefined}
      title={label}
      className="grid size-8 place-items-center rounded-lg text-muted hover:bg-sunken hover:text-fg disabled:hover:bg-transparent"
    >
      {busy ? (
        <span aria-hidden="true" className="inline-block size-4 animate-spin rounded-full border-2 border-line border-t-accent" />
      ) : (
        <Icon name={icon} className="size-[18px]" />
      )}
    </button>
  )
}

// What a printed chat says for a question that has no result table.
function printMessage(turn) {
  if (turn.status === 'clarify') return `QueryMind asked: ${turn.response.clarification.question}`
  if (turn.status === 'declined') return `I can't answer this: ${turn.response.message}`
  if (turn.status === 'explained') return turn.response.message
  return turn.status === 'stopped' ? 'Stopped before an answer.' : turn.error ?? ''
}

export default function App() {
  const { theme, setTheme } = useTheme()
  const [me, setMe] = useState(null)
  const [startupError, setStartupError] = useState(null)

  useEffect(() => {
    getMe()
      .then(setMe)
      .catch((error) => setStartupError(error.message))
  }, [])

  if (startupError) {
    return <p className="p-8 text-sm text-danger">{startupError}</p>
  }
  if (!me) return null
  // A shared chat's page (/shared/<token>): after sign-in, back here.
  const sharedToken = window.location.pathname.match(/^\/shared\/([^/]+)$/)?.[1] ?? null
  if (me.auth_enabled && !me.user) {
    const failed = new URLSearchParams(window.location.search).get('signin') === 'failed'
    return <SignIn providers={me.providers} failed={failed} next={sharedToken ? window.location.pathname : null} />
  }
  if (sharedToken) return <SharedChat token={sharedToken} />
  return <Workspace me={me} setMe={setMe} theme={theme} setTheme={setTheme} />
}

function Workspace({ me, setMe, theme, setTheme }) {
  const [databases, setDatabases] = useState([])
  const [database, setDatabase] = useState(null)
  const [health, setHealth] = useState(null)
  const [providers, setProviders] = useState([])
  const [index, setIndex] = useState([]) // saved chats: id, database, title, updated_at
  const [loaded, setLoaded] = useState({}) // chats opened or started here, with their turns
  const [activeId, setActiveId] = useState(null)
  // The chat open in this tab before a reload (kept per tab: a new visit starts a new chat).
  const [lastOpen] = useState(() => sessionStorage.getItem(ACTIVE_KEY))
  const [ownKey, setOwnKeyState] = useState(loadOwnKey)
  const [recent, setRecent] = useState(loadRecent) // databases used last in this browser
  const [memory, setMemory] = useState(loadMemory)
  const [draft, setDraft] = useState('')
  const [problem, setProblem] = useState(null)
  const [navOpen, setNavOpen] = useState(false)
  const [schemaOpen, setSchemaOpen] = useState(false)
  const [settingsTab, setSettingsTab] = useState(null) // the open Settings tab; null when closed
  const [schema, setSchema] = useState(null)
  const [schemaVersion, setSchemaVersion] = useState(0) // bumped when notes change
  const [addOpen, setAddOpen] = useState(false)
  const [describing, setDescribing] = useState(null) // the database whose notes the model is writing
  const [connectionFor, setConnectionFor] = useState(null) // the connected database being edited
  const [toast, setToast] = useState(null) // a short confirmation at the bottom of the screen
  const [signingOut, setSigningOut] = useState(false) // asking "Sign out?"
  const [printingChat, setPrintingChat] = useState(null) // {chat, database} while printing a chat
  // Each part loads on its own, and its placeholder goes as soon as it is here.
  const [databasesLoading, setDatabasesLoading] = useState(true)
  const [chatsLoading, setChatsLoading] = useState(true)
  const [opening, setOpening] = useState(lastOpen) // the saved chat being fetched (at start: the reloaded one)
  const dirty = useRef(new Set())
  const input = useRef(null)
  const end = useRef(null)

  const chat = activeId ? (loaded[activeId] ?? null) : null
  const turns = useMemo(() => chat?.turns ?? [], [chat])

  setOwnKey(ownKey)
  useEffect(() => saveOwnKey(ownKey), [ownKey])
  useEffect(() => saveMemory(memory), [memory])

  useEffect(() => {
    // The databases and the chats load side by side; each shows as soon as it arrives.
    const databasesReady = getDatabases()
      .then((list) => {
        setDatabases(list)
        // Keep the database picked so far if it exists, else the one used last, else the first.
        setDatabase((picked) =>
          list.some((db) => db.id === picked) ? picked : (recent.find((id) => list.some((db) => db.id === id)) ?? list[0]?.id ?? null),
        )
        return list
      })
      .finally(() => setDatabasesLoading(false))
    const chatsReady = listChats()
      .then(async (saved) => {
        // Chats saved in this browser before they were kept on the server move over once.
        const legacy = takeLegacyChats()
        for (const old of legacy) await saveChat(forSaving({ ...old, title: chatTitle(old) }))
        const chats = legacy.length ? await listChats() : saved
        setIndex(chats)
        const last = lastOpen ? chats.find((c) => c.id === lastOpen) : null
        if (last) {
          setDatabase(last.database)
          open(last.id)
        } else {
          setOpening(null)
          // A new visit: a new chat on the database used last (or the newest chat's), until the
          // database list confirms it.
          setDatabase((picked) => picked ?? recent[0] ?? chats[0]?.database ?? null)
        }
        return chats
      })
      .finally(() => setChatsLoading(false))
    Promise.all([databasesReady, chatsReady]).catch((error) => setProblem(error.message))
    getHealth().then(setHealth).catch(() => {})
    getProviders().then(setProviders).catch(() => {})
    // Startup only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  useEffect(() => {
    if (database) setRecent(rememberDatabase(database))
  }, [database])

  useEffect(() => {
    if (activeId) sessionStorage.setItem(ACTIVE_KEY, activeId)
    else sessionStorage.removeItem(ACTIVE_KEY)
  }, [activeId])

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
          .catch((error) => setProblem(`This chat could not be saved: ${error.message}`))
      }
    }, SAVE_DELAY_MS)
    return () => clearTimeout(timer)
  }, [loaded])

  useEffect(() => {
    if (!schemaOpen || !database) return
    setSchema((shown) => (shown?.name === database ? shown : null)) // after an edit, keep it while it reloads
    getSchema(database)
      .then(setSchema)
      .catch(() => setSchemaOpen(false))
  }, [schemaOpen, database, schemaVersion])

  const refreshDatabases = () =>
    getDatabases()
      .then(setDatabases)
      .catch((error) => setProblem(error.message))

  // After a chat's first question the box moves from the start screen to the bottom: keep typing there.
  const hasTurns = turns.length > 0
  useEffect(() => {
    if (hasTurns && document.activeElement === document.body) input.current?.focus()
  }, [hasTurns])

  // Follow the newest question, and again when its answer (or clarifying question) arrives.
  const latest = turns.at(-1)
  useEffect(() => {
    end.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' })
  }, [activeId, turns.length, latest?.status])

  // A new chat swaps the bottom box for the start screen's: focus the new box once it is there.
  const [focusRequest, setFocusRequest] = useState(0)
  useEffect(() => {
    if (focusRequest) input.current?.focus()
  }, [focusRequest])

  function newChat() {
    setActiveId(null)
    setDraft('')
    setNavOpen(false)
    setFocusRequest((n) => n + 1)
  }

  useEffect(() => {
    function onKey(event) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        newChat()
      } else if ((event.metaKey || event.ctrlKey) && event.key === ',') {
        event.preventDefault()
        setSettingsTab('general')
      } else if (event.key === '/' && !typing(event.target)) {
        event.preventDefault()
        input.current?.focus()
      } else if (event.key === 'Escape') {
        setNavOpen(false)
        setSchemaOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  function changeChat(id, change) {
    dirty.current.add(id)
    setLoaded((all) => (all[id] ? { ...all, [id]: change(all[id]) } : all))
  }

  const updateTurn = (chatId, turnId, patch) =>
    changeChat(chatId, (c) => ({
      ...c,
      turns: c.turns.map((t) => (t.id === turnId ? { ...t, ...patch(t) } : t)),
    }))

  const provider = providers.find((p) => p.id === ownKey?.provider)
  const memorySize =
    memory ??
    (ownKey && provider ? provider.memory[ownKey.plan]?.turns : null) ??
    health?.memory?.recommended ??
    health?.memory?.default ??
    5

  // The questions being answered, so Stop can cancel the open chat's. Each run has its own id: a
  // question asked again (Try again) is a new run, and the earlier run's late news is ignored.
  const running = useRef(new Map()) // turn id -> {controller, chatId, runId}
  const stop = () =>
    running.current.forEach((entry) => entry.chatId === activeId && entry.controller.abort())

  async function run(chatId, turn, earlier, { title = false } = {}) {
    const history = buildHistory(earlier, memorySize)
    const controller = new AbortController()
    const runId = newId()
    running.current.set(turn.id, { controller, chatId, runId })
    // Changes from this run apply only while it is still the turn's run.
    const mine = (patch) => updateTurn(chatId, turn.id, (t) => (t.runId === runId ? patch(t) : {}))
    updateTurn(chatId, turn.id, () => ({ runId, startedAt: Date.now() }))
    const addStep = (step) => mine((t) => ({ steps: [...(t.steps ?? []), step] }))
    try {
      // The result is shown as soon as it arrives; its explanation (the summary below it) follows.
      const response = await askStream({ ...turn, history, title }, addStep, {
        signal: controller.signal,
        onResult: (result) => mine(() => ({ status: result.status, response: result })),
        // A short name for a new chat, unless it was renamed meanwhile.
        onTitle: (name) => changeChat(chatId, (c) => (c.renamed ? c : { ...c, title: name })),
        onExplanation: (explanation) =>
          mine((t) => ({ response: { ...t.response, explanation, explanation_pending: false } })),
      })
      mine(() => ({ status: response.status, response }))
      if (response.demo_remaining != null) {
        setMe((m) => ({ ...m, demo: { ...m.demo, remaining: response.demo_remaining } }))
      }
    } catch (error) {
      if (error?.name === 'AbortError') mine(() => ({ status: 'stopped' }))
      else mine(() => ({ status: 'error', error: error.message }))
    } finally {
      if (running.current.get(turn.id)?.runId === runId) running.current.delete(turn.id)
    }
  }

  function askQuestion(question) {
    const turn = { id: newId(), question, database, clarifications: [], status: 'loading', steps: [] }
    let chatId = chat?.id
    if (chatId) {
      changeChat(chatId, (c) => ({ ...c, turns: [...c.turns, turn] }))
    } else {
      chatId = newId()
      dirty.current.add(chatId)
      setLoaded((all) => ({ ...all, [chatId]: { id: chatId, database, title: question, turns: [turn] } }))
      setActiveId(chatId)
    }
    setDraft('')
    run(chatId, turn, turns, { title: !chat?.id })
  }

  // Ask a question that failed (a lost connection, a quota) again, in the same place.
  function retry(turn) {
    const next = { ...turn, status: 'loading', steps: [], error: undefined }
    updateTurn(chat.id, turn.id, () => next)
    run(chat.id, next, turns.slice(0, turns.findIndex((t) => t.id === turn.id)))
  }

  function choose(turn, answer) {
    const next = { ...turn, clarifications: [...turn.clarifications, answer], status: 'loading', steps: [] }
    updateTurn(chat.id, turn.id, () => next)
    run(chat.id, next, turns.slice(0, turns.findIndex((t) => t.id === turn.id)))
  }



  // Ask turn `turn` again as a new version (edited text, or the same question for a retry); the turns
  // after it stay with the earlier version.
  function askAgain(turn, question, clarifications = []) {
    const index = turns.findIndex((t) => t.id === turn.id)
    if (index < 0 || !chat) return
    const fresh = { id: newId(), question, database, clarifications, status: 'loading', steps: [] }
    changeChat(chat.id, (c) => ({ ...c, turns: newVersion(c.turns, index, fresh) }))
    run(chat.id, fresh, turns.slice(0, index))
  }

  function showVersion(turn, k) {
    const index = turns.findIndex((t) => t.id === turn.id)
    if (index >= 0 && chat) changeChat(chat.id, (c) => ({ ...c, turns: switchVersion(c.turns, index, k) }))
  }

  // A new chat with everything up to and including `turn`; the original stays as it is.
  function branch(turn) {
    const index = turns.findIndex((t) => t.id === turn.id)
    if (index < 0 || !chat) return
    const id = newId()
    const title = `${chat.title || chatTitle(chat)} (branch)`
    dirty.current.add(id)
    setLoaded((all) => ({ ...all, [id]: { id, database: chat.database, title, renamed: true, turns: branchTurns(turns, index) } }))
    setActiveId(id)
  }

  async function open(id) {
    setNavOpen(false)
    let target = loaded[id]
    if (!target) {
      setOpening(id)
      try {
        target = await getChat(id)
      } catch (error) {
        setProblem(error.message)
        return
      } finally {
        setOpening(null)
      }
      setLoaded((all) => ({ ...all, [id]: target }))
    }
    setActiveId(id)
    setDatabase(target.database)
  }

  // Sharing: a chat's read-only link, copied to the clipboard; stopping it is in Settings.
  const markShared = (id, shared) => setIndex((all) => all.map((c) => (c.id === id ? { ...c, shared } : c)))
  async function copyShareLink(id) {
    const { url } = await shareChat(id)
    await copyText(`${window.location.origin}${url}`)
    markShared(id, true)
  }
  const [sharingId, setSharingId] = useState(null) // the chat whose link is being made and copied
  async function share(id) {
    if (!index.some((c) => c.id === id)) return flash('Ask a question first: a chat can be shared once it is saved.')
    setSharingId(id)
    try {
      await copyShareLink(id)
      flash('Link copied. Anyone signed in with it can view this chat.')
    } catch (error) {
      setProblem(error.message)
    } finally {
      setSharingId(null)
    }
  }
  function stopSharing(id) {
    unshareChat(id)
      .then(() => markShared(id, false))
      .catch((error) => setProblem(error.message))
  }

  // A whole chat as a Markdown file, or printed (to PDF). A chat not opened yet is fetched first.
  async function exportChat(id, kind) {
    let target = loaded[id]
    try {
      target ??= await getChat(id)
    } catch (error) {
      setProblem(error.message)
      return
    }
    const titled = { ...target, title: target.title || chatTitle(target) }
    const name = databases.find((db) => db.id === target.database)?.name ?? target.database
    if (kind === 'pdf') return setPrintingChat({ chat: titled, database: name })
    const text = chatMarkdown(titled, { database: name })
    saveFile(new Blob([text], { type: 'text/markdown' }), chatFileName(titled.title))
  }

  // Every chat in one Markdown file, named by today's date.
  async function exportAllChats() {
    try {
      const all = await exportChats()
      const nameOf = (id) => databases.find((db) => db.id === id)?.name ?? id
      const titled = all.map((c) => ({ ...c, title: c.title || chatTitle(c) }))
      const day = new Date().toISOString().slice(0, 10)
      saveFile(new Blob([chatsMarkdown(titled, nameOf)], { type: 'text/markdown' }), `querymind-chats-${day}.md`)
    } catch (error) {
      setProblem(error.message)
    }
  }

  // Delete every chat; the list empties and an open chat closes.
  async function clearAllChats() {
    try {
      await removeAllChats()
    } catch (error) {
      setProblem(error.message)
      return
    }
    dirty.current.clear()
    setIndex([])
    setLoaded({})
    setActiveId(null)
    flash('All chats deleted.')
  }

  async function forget(id) {
    try {
      if (index.some((c) => c.id === id)) await removeChat(id)
    } catch (error) {
      setProblem(error.message)
      return
    }
    dirty.current.delete(id)
    setIndex((all) => all.filter((c) => c.id !== id))
    setLoaded(({ [id]: _, ...rest }) => rest)
    if (id === activeId) setActiveId(null)
  }

  // Rename or pin a chat: shown at once, then saved (a chat not saved yet takes it with it).
  function changeChatInfo(id, change) {
    setIndex((all) => all.map((c) => (c.id === id ? { ...c, ...change } : c)))
    setLoaded((all) => (all[id] ? { ...all, [id]: { ...all[id], ...change, renamed: all[id].renamed || 'title' in change } } : all))
    if (index.some((c) => c.id === id)) {
      updateChat(id, change).catch((error) => setProblem(`This chat could not be changed: ${error.message}`))
    }
  }

  function selectDatabase(id) {
    if (id !== database) {
      setDatabase(id)
      setActiveId(null)
    }
    setNavOpen(false)
  }

  // An upload nobody named also takes the model's name for it (a connection keeps its database's).
  async function databaseAdded(record, { named = true } = {}) {
    setAddOpen(false)
    await refreshDatabases()
    selectDatabase(record.id)
    describe(record.id, { rename: !named })
  }

  function flash(message) {
    setToast(message)
    setTimeout(() => setToast((shown) => (shown === message ? null : shown)), 2500)
  }

  // The model writes the database's description, example questions and definitions, and saves them.
  async function describe(id, { rename = false } = {}) {
    setDescribing(id)
    try {
      await describeDatabase(id, { rename })
      await refreshDatabases()
      setSchemaVersion((v) => v + 1)
    } catch (error) {
      setProblem(error.message)
    } finally {
      setDescribing((current) => (current === id ? null : current))
    }
  }

  // What a database's menu in the sidebar does.
  const databaseActions = {
    schema(db) {
      selectDatabase(db.id)
      setSchemaOpen(true)
    },
    rename(db, name) {
      renameDatabase(db.id, name)
        .then(refreshDatabases)
        .catch((error) => setProblem(error.message))
    },
    connection(db) {
      setConnectionFor(db)
      setNavOpen(false)
    },
    refresh(db) {
      refreshDatabase(db.id)
        .then(() => {
          setSchemaVersion((v) => v + 1)
          flash('Tables and columns read again.')
        })
        .catch((error) => setProblem(error.message))
    },
    remove(db) {
      deleteDatabase(db.id)
        .then(() => databaseDeleted(db.id))
        .catch((error) => setProblem(error.message))
    },
  }

  // From the schema window: change the saved notes (description, definitions) and show the result.
  async function changeNotes(change) {
    const notes = await getNotes(database)
    await saveNotes(database, change(notes))
    setSchemaVersion((v) => v + 1)
    refreshDatabases()
  }

  function databaseDeleted(id) {
    const gone = new Set(index.filter((c) => c.database === id).map((c) => c.id))
    Object.values(loaded).forEach((c) => c.database === id && gone.add(c.id))
    gone.forEach((chatId) => dirty.current.delete(chatId))
    setIndex((all) => all.filter((c) => !gone.has(c.id)))
    setLoaded((all) => Object.fromEntries(Object.entries(all).filter(([chatId]) => !gone.has(chatId))))
    if (gone.has(activeId)) setActiveId(null)
    const left = databases.filter((db) => db.id !== id)
    setDatabases(left)
    if (database === id) setDatabase(left[0]?.id ?? null)
  }

  const chats = useMemo(() => {
    const titled = (c) => c.title || chatTitle(c)
    const listed = index.map((c) => (loaded[c.id] ? { ...c, title: titled(loaded[c.id]) } : c))
    const fresh = Object.values(loaded)
      .filter((c) => !index.some((i) => i.id === c.id))
      .map((c) => ({ id: c.id, database: c.database, title: titled(c), pinned: Boolean(c.pinned), updated_at: new Date().toISOString() }))
    return [...fresh, ...listed]
  }, [index, loaded])

  const current = databases.find((db) => db.id === database)
  const busy = turns.some((turn) => turn.status === 'loading')
  // The free demo covers the shared databases; databases you add need your own key.
  const needsKey = me.auth_enabled && !ownKey && Boolean(current) && current.kind !== 'shared'
  const demo = !ownKey && !needsKey && me.demo

  const notices = (
    <>
      {needsKey && (
        <p className="text-center text-xs text-muted">
          Questions about your own databases use your own API key ·{' '}
          <button type="button" onClick={() => setSettingsTab('model')} className="text-accent hover:underline">
            Add your API key
          </button>
        </p>
      )}
      {demo && (
        <p className="text-center text-xs text-muted">
          Free demo: {demo.remaining} of {demo.limit} questions left today ·{' '}
          <button type="button" onClick={() => setSettingsTab('model')} className="text-accent hover:underline">
            Add your API key
          </button>
        </p>
      )}
    </>
  )
  const composer = (
    <Composer
      draft={draft}
      onDraft={setDraft}
      onAsk={askQuestion}
      onStop={busy ? stop : null}
      disabled={busy || !database || needsKey}
      inputRef={input}
    />
  )
  // While a chat loads (the one open before a reload, or one picked in the sidebar): its placeholder.
  const placeholder = Boolean(opening)
  const starting = turns.length === 0 && !placeholder // a new chat: the start screen, with the question box in it

  return (
    <div className="flex h-dvh overflow-hidden">
      <Sidebar
        open={navOpen}
        onClose={() => setNavOpen(false)}
        databases={orderByRecent(databases, recent, index)}
        database={database}
        onSelectDatabase={selectDatabase}
        onDatabaseAction={databaseActions}
        chats={chats}
        activeChat={activeId}
        onOpenChat={open}
        onDeleteChat={forget}
        onRenameChat={(id, title) => changeChatInfo(id, { title })}
        onPinChat={(id, pinned) => changeChatInfo(id, { pinned })}
        onExportChat={exportChat}
        onShareChat={(target) => share(target.id)}
        onNewChat={newChat}
        onAddDatabase={() => {
          setAddOpen(true)
          setNavOpen(false)
        }}
        user={me.auth_enabled ? me.user : null}
        demo={me.auth_enabled}
        databasesLoading={databasesLoading}
        chatsLoading={chatsLoading}
        onSettings={() => {
          setSettingsTab(me.auth_enabled && me.user ? 'account' : 'general')
          setNavOpen(false)
        }}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-12 shrink-0 items-center gap-3 border-b border-line px-4">
          <button type="button" onClick={() => setNavOpen(true)} aria-label="Open menu" className="text-muted hover:text-fg md:hidden">
            <Icon name="menu" className="size-5" />
          </button>
          <p className="flex min-w-0 flex-1 items-baseline gap-2">
            <span className="truncate text-sm font-medium">{current?.name ?? 'QueryMind'}</span>
            {current && <span className="shrink-0 text-xs text-faint">{databaseDetail(current, me.auth_enabled)}</span>}
          </p>
          {chat && index.some((c) => c.id === chat.id) && (
            <HeaderButton icon="share" label="Share" busy={sharingId === chat.id} onClick={() => share(chat.id)} />
          )}
          {database && <HeaderButton icon="map" label="Schema" onClick={() => setSchemaOpen(!schemaOpen)} pressed={schemaOpen} />}
        </header>

        {/* relative: hidden screen-reader text (absolutely placed) stays inside this scrolling area */}
        <main className="relative flex-1 overflow-y-auto">
          {problem && (
            <p role="alert" className="mx-auto max-w-5xl px-4 pt-4 text-sm text-danger md:px-8">
              {problem}
            </p>
          )}
          {placeholder ? (
            <div className="mx-auto max-w-5xl px-4 py-8 md:px-8">
              <ChatPlaceholder />
            </div>
          ) : starting ? (
            <StartScreen
              loading={databasesLoading || (Boolean(describing) && describing === database)}
              database={current}
              demo={me.auth_enabled}
              composer={composer}
              notices={notices}
              onAsk={askQuestion}
              onShowSchema={() => setSchemaOpen(true)}
              onDescribe={current && current.kind !== 'shared' ? () => describe(current.id) : null}
              onAddDatabase={() => setAddOpen(true)}
            />
          ) : (
            <div className="mx-auto max-w-5xl space-y-12 px-4 py-8 md:px-8">
              {turns.map((turn) => (
                <Turn
                  key={turn.id}
                  turn={turn}
                  onChoose={(answer) => choose(turn, answer)}
                  onEdit={(question) => askAgain(turn, question)}
                  onRetryQuestion={() => askAgain(turn, turn.question, turn.clarifications)}
                  onSwitchVersion={(k) => showVersion(turn, k)}
                  onBranch={() => branch(turn)}
                  onRetryWith={(choice) => askAgain(turn, turn.question, [...turn.clarifications, choice])}
                  onAsk={askQuestion}
                  onDraft={(text) => {
                    setDraft(text)
                    setFocusRequest((n) => n + 1)
                  }}
                  onRetry={() => retry(turn)}
                  busy={busy}
                />
              ))}
              <div ref={end} className="scroll-mb-8" /> {/* scrolled to with the padding below it */}
            </div>
          )}
        </main>

        {!starting && (
          <div className="shrink-0 px-4 pb-3 md:px-8">
            <div className="mx-auto max-w-5xl space-y-2">
              {notices}
              {composer}
            </div>
          </div>
        )}
      </div>

      {schemaOpen && (
        <SchemaWindow
          open
          schema={schema}
          name={current?.name}
          onClose={() => setSchemaOpen(false)}
          onSaveNotes={current && current.kind !== 'shared' ? changeNotes : null}
        />
      )}
      {connectionFor && (
        <ConnectionWindow
          database={connectionFor}
          onClose={() => setConnectionFor(null)}
          onChanged={() => {
            refreshDatabases()
            setSchemaVersion((v) => v + 1)
          }}
        />
      )}
      {printingChat && (
        <PrintSheet database={printingChat.database} onDone={() => setPrintingChat(null)}>
          <h1 className="mt-2 text-xl font-semibold">{printingChat.chat.title}</h1>
          {printingChat.chat.turns.map((turn) => (
            <PrintResult
              key={turn.id}
              question={turn.question}
              response={turn.status === 'answered' ? turn.response : null}
              message={turn.status === 'answered' ? null : printMessage(turn)}
            />
          ))}
        </PrintSheet>
      )}
      <ConfirmDialog
        open={signingOut}
        title="Sign out?"
        action="Sign out"
        danger={false}
        onCancel={() => setSigningOut(false)}
        onConfirm={() => signOut().finally(() => window.location.assign('/'))}
      >
        <p>You will need to sign in again with Google or GitHub to see your chats.</p>
      </ConfirmDialog>
      {toast && (
        <p
          role="status"
          className="qm-toast fixed top-14 left-1/2 z-50 -translate-x-1/2 rounded-full bg-fg px-4 py-2 text-sm text-surface shadow-lg"
        >
          {toast}
        </p>
      )}
      <AddDatabase open={addOpen} onClose={() => setAddOpen(false)} onAdded={databaseAdded} limits={health?.uploads} />
      <Settings
        open={settingsTab !== null}
        tab={settingsTab ?? 'general'}
        onTab={setSettingsTab}
        onClose={() => setSettingsTab(null)}
        theme={theme}
        onTheme={setTheme}
        memory={memory}
        onMemory={setMemory}
        health={health}
        me={me}
        providers={providers}
        ownKey={ownKey}
        onOwnKey={setOwnKeyState}
        onSignOut={() => setSigningOut(true)}
        sharedChats={index
          .filter((c) => c.shared)
          .map((c) => ({ ...c, databaseName: databases.find((db) => db.id === c.database)?.name ?? c.database }))}
        onCopyShared={copyShareLink}
        onStopSharing={stopSharing}
        onExportChats={exportAllChats}
        onClearChats={clearAllChats}
        chatCount={index.length}
        onDeleteAccount={() =>
          deleteAccount()
            .then(() => window.location.assign('/'))
            .catch((error) => setProblem(error.message))
        }
      />
    </div>
  )
}
