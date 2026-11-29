import { useEffect, useRef, useState } from 'react'

import { askStream, getDatabases, getSchema, sendFeedback } from './api.js'
import Composer from './components/Composer.jsx'
import Icon from './components/Icon.jsx'
import SchemaPanel from './components/SchemaPanel.jsx'
import Sidebar from './components/Sidebar.jsx'
import Turn from './components/Turn.jsx'
import { useTheme } from './theme.js'

let nextId = 1

const typing = (target) =>
  target instanceof HTMLElement && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))

export default function App() {
  const { theme, setTheme } = useTheme()
  const [databases, setDatabases] = useState([])
  const [database, setDatabase] = useState(null)
  const [turns, setTurns] = useState([])
  const [draft, setDraft] = useState('')
  const [startupError, setStartupError] = useState(null)
  const [navOpen, setNavOpen] = useState(false)
  const [schemaOpen, setSchemaOpen] = useState(false)
  const [schema, setSchema] = useState(null)
  const input = useRef(null)
  const end = useRef(null)

  useEffect(() => {
    getDatabases()
      .then((list) => {
        setDatabases(list)
        setDatabase(list[0]?.name ?? null)
      })
      .catch((error) => setStartupError(error.message))
  }, [])

  useEffect(() => {
    if (!schemaOpen || !database) return
    setSchema(null)
    getSchema(database)
      .then(setSchema)
      .catch(() => setSchemaOpen(false))
  }, [schemaOpen, database])

  // Follow the newest question, and again when its answer (or clarifying question) arrives.
  const latest = turns.at(-1)
  useEffect(() => {
    end.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' })
  }, [turns.length, latest?.status])

  function newChat() {
    setTurns([])
    setDraft('')
    setNavOpen(false)
    input.current?.focus()
  }

  useEffect(() => {
    function onKey(event) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        newChat()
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

  const update = (id, patch) =>
    setTurns((all) => all.map((turn) => (turn.id === id ? { ...turn, ...patch(turn) } : turn)))

  async function run(turn) {
    const addStep = (step) => update(turn.id, (t) => ({ steps: [...(t.steps ?? []), step] }))
    try {
      const response = await askStream(turn, addStep)
      update(turn.id, () => ({ status: response.status, response }))
    } catch (error) {
      update(turn.id, () => ({ status: 'error', error: error.message }))
    }
  }

  function askQuestion(question) {
    const turn = { id: nextId++, question, database, clarifications: [], status: 'loading', steps: [] }
    setTurns((all) => [...all, turn])
    setDraft('')
    run(turn)
  }

  function choose(turn, answer) {
    const next = { ...turn, clarifications: [...turn.clarifications, answer], status: 'loading', steps: [] }
    update(turn.id, () => next)
    run(next)
  }

  async function rate(turn, rating) {
    try {
      await sendFeedback({ ...turn, sql: turn.response.sql, rating })
      update(turn.id, () => ({ feedback: rating }))
    } catch (error) {
      update(turn.id, () => ({ feedback: { error: error.message } }))
    }
  }

  function edit(question) {
    setDraft(question)
    input.current?.focus()
  }

  function selectDatabase(name) {
    if (name !== database) {
      setDatabase(name)
      setTurns([])
    }
    setNavOpen(false)
  }

  const current = databases.find((db) => db.name === database)
  const busy = turns.some((turn) => turn.status === 'loading')

  return (
    <div className="flex h-dvh overflow-hidden">
      <Sidebar
        open={navOpen}
        onClose={() => setNavOpen(false)}
        databases={databases}
        database={database}
        onSelect={selectDatabase}
        onNewChat={newChat}
        theme={theme}
        onTheme={setTheme}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center gap-3 border-b border-line px-4">
          <button
            type="button"
            onClick={() => setNavOpen(true)}
            aria-label="Open menu"
            className="text-muted hover:text-fg md:hidden"
          >
            <Icon name="menu" className="size-5" />
          </button>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium">{current?.name ?? 'QueryMind'}</p>
            {current?.description && <p className="truncate text-xs text-muted">{current.description}</p>}
          </div>
          {database && (
            <button
              type="button"
              onClick={() => setSchemaOpen(!schemaOpen)}
              aria-pressed={schemaOpen}
              className="text-sm text-muted hover:text-fg"
            >
              Schema
            </button>
          )}
        </header>

        <main className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-5xl space-y-12 px-4 py-8 md:px-8">
            {startupError && <p className="text-sm text-danger">{startupError}</p>}
            {turns.length === 0 && current && (
              <div className="max-w-prose space-y-4 pt-8">
                <h1 className="text-2xl font-semibold tracking-tight">Ask a question about {current.name}</h1>
                {current.description && <p className="text-muted">{current.description}</p>}
                {current.examples.length > 0 && (
                  <ul className="space-y-2">
                    {current.examples.map((example) => (
                      <li key={example}>
                        <button
                          type="button"
                          onClick={() => askQuestion(example)}
                          className="text-left text-accent hover:underline"
                        >
                          {example}
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
            {turns.map((turn) => (
              <Turn
                key={turn.id}
                turn={turn}
                onChoose={(answer) => choose(turn, answer)}
                onRate={(rating) => rate(turn, rating)}
                onEdit={edit}
              />
            ))}
            <div ref={end} />
          </div>
        </main>

        <div className="shrink-0 px-4 pb-3 md:px-8">
          <div className="mx-auto max-w-5xl">
            <Composer
              draft={draft}
              onDraft={setDraft}
              onAsk={askQuestion}
              disabled={busy || !database}
              inputRef={input}
            />
          </div>
        </div>
      </div>

      {schemaOpen && <SchemaPanel schema={schema} onClose={() => setSchemaOpen(false)} />}
    </div>
  )
}
