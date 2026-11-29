import { useEffect, useRef, useState } from 'react'

import { ask, getDatabases, getSchema, sendFeedback } from './api.js'
import Composer from './components/Composer.jsx'
import SchemaPanel from './components/SchemaPanel.jsx'
import Turn from './components/Turn.jsx'

let nextId = 1

export default function App() {
  const [databases, setDatabases] = useState([])
  const [database, setDatabase] = useState(null)
  const [turns, setTurns] = useState([])
  const [startupError, setStartupError] = useState(null)
  const [schemaOpen, setSchemaOpen] = useState(false)
  const [schema, setSchema] = useState(null)
  const end = useRef(null)

  useEffect(() => {
    getDatabases()
      .then((list) => {
        setDatabases(list)
        setDatabase(list[0]?.name ?? null)
      })
      .catch((error) => setStartupError(error.message))
  }, [])

  // Follow the newest question, and again when its answer (or clarifying question) arrives.
  const latest = turns.at(-1)
  useEffect(() => {
    end.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' })
  }, [turns.length, latest?.status])

  useEffect(() => {
    if (!schemaOpen || !database) return
    setSchema(null)
    getSchema(database)
      .then(setSchema)
      .catch(() => setSchemaOpen(false))
  }, [schemaOpen, database])

  const update = (id, patch) =>
    setTurns((all) => all.map((turn) => (turn.id === id ? { ...turn, ...patch } : turn)))

  async function run(turn) {
    try {
      const response = await ask(turn)
      update(turn.id, { status: response.status, response })
    } catch (error) {
      update(turn.id, { status: 'error', error: error.message })
    }
  }

  function askQuestion(question) {
    const turn = { id: nextId++, question, database, clarifications: [], status: 'loading' }
    setTurns((all) => [...all, turn])
    run(turn)
  }

  function choose(turn, answer) {
    const next = { ...turn, clarifications: [...turn.clarifications, answer], status: 'loading' }
    update(turn.id, next)
    run(next)
  }

  async function rate(turn, rating) {
    try {
      await sendFeedback({ ...turn, sql: turn.response.sql, rating })
      update(turn.id, { feedback: rating })
    } catch (error) {
      update(turn.id, { feedback: { error: error.message } })
    }
  }

  const current = databases.find((db) => db.name === database)
  const busy = turns.some((turn) => turn.status === 'loading')

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-10 border-b border-neutral-200 bg-white">
        <div className="mx-auto flex max-w-2xl items-center justify-between px-4 py-3">
          <h1 className="font-semibold">QueryMind</h1>
          <div className="flex items-center gap-3 text-sm">
            {databases.length > 1 && (
              <select
                aria-label="Database"
                value={database ?? ''}
                onChange={(event) => setDatabase(event.target.value)}
                className="rounded border border-neutral-300 px-2 py-1"
              >
                {databases.map((db) => (
                  <option key={db.name}>{db.name}</option>
                ))}
              </select>
            )}
            {database && (
              <button
                type="button"
                onClick={() => setSchemaOpen(true)}
                className="text-neutral-500 hover:text-neutral-900"
              >
                Schema
              </button>
            )}
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-2xl flex-1 space-y-8 px-4 py-8">
        {startupError && <p className="text-sm text-red-600">{startupError}</p>}
        {turns.length === 0 && current && (
          <div className="space-y-3">
            {current.description && <p className="text-neutral-500">{current.description}</p>}
            {current.examples.length > 0 && (
              <ul className="space-y-1">
                <li className="text-sm text-neutral-500">Try asking:</li>
                {current.examples.map((example) => (
                  <li key={example}>
                    <button
                      type="button"
                      onClick={() => askQuestion(example)}
                      className="text-left text-sm text-blue-600 hover:underline"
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
          />
        ))}
        <div ref={end} />
      </main>

      <footer className="sticky bottom-0 z-10 border-t border-neutral-200 bg-white">
        <div className="mx-auto max-w-2xl px-4 py-3">
          <Composer onAsk={askQuestion} disabled={busy || !database} />
        </div>
      </footer>

      {schemaOpen && <SchemaPanel schema={schema} onClose={() => setSchemaOpen(false)} />}
    </div>
  )
}
