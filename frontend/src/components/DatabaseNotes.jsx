import { useEffect, useState } from 'react'

import {
  deleteDatabase,
  draftNotes,
  getConnection,
  getNotes,
  getSchema,
  refreshDatabase,
  renameDatabase,
  saveNotes,
  testSavedConnection,
  updateConnection,
} from '../api.js'
import ConnectForm, { ENGINES, toRequest } from './ConnectForm.jsx'
import Dialog, { DialogHeader } from './Dialog.jsx'

const box = 'rounded-lg border border-line bg-surface px-3 py-2 text-sm'
const field = `w-full ${box}`

// Fill only what is still empty, so a draft never overwrites what someone wrote.
export function mergeDraft(notes, draft) {
  const tables = { ...notes.tables }
  for (const [table, info] of Object.entries(draft.tables)) {
    const current = tables[table] ?? { description: '', columns: {} }
    const columns = { ...current.columns }
    for (const [column, note] of Object.entries(info.columns)) columns[column] ||= note
    tables[table] = { description: current.description || info.description, columns }
  }
  const known = new Set(notes.glossary.map((g) => g.term.toLowerCase()))
  return {
    ...notes,
    description: notes.description || draft.description,
    examples: notes.examples.length ? notes.examples : draft.examples,
    tables,
    glossary: [...notes.glossary, ...draft.glossary.filter((g) => !known.has(g.term.toLowerCase()))],
  }
}

function Section({ title, hint, children }) {
  return (
    <section className="space-y-2 border-t border-line pt-5">
      <h3 className="text-sm font-medium">{title}</h3>
      {hint && <p className="text-xs text-muted">{hint}</p>}
      {children}
    </section>
  )
}

// How to reach a connected database: change the details, or re-read its tables.
function ConnectionSection({ id, onChanged }) {
  const [form, setForm] = useState(null)
  const [status, setStatus] = useState(null)

  useEffect(() => {
    getConnection(id)
      .then(({ has_password, ...details }) =>
        setForm({ ...details, port: String(details.port), password: '', savedPassword: has_password }),
      )
      .catch((error) => setStatus({ error: error.message }))
  }, [id])

  async function save(event) {
    event.preventDefault()
    setStatus({ busy: 'save' })
    try {
      const { savedPassword, ...details } = form
      const updated = await updateConnection(id, toRequest(details))
      setForm({ ...form, password: '', savedPassword: savedPassword || Boolean(form.password) })
      setStatus({ info: ['Connection saved.', ...updated.warnings] })
      onChanged()
    } catch (error) {
      setStatus({ error: error.message })
    }
  }

  async function refresh() {
    setStatus({ busy: 'refresh' })
    try {
      await refreshDatabase(id)
      setStatus({ info: ['Tables and columns read again.'] })
      onChanged()
    } catch (error) {
      setStatus({ error: error.message })
    }
  }

  if (!form) return status?.error ? <p className="text-sm text-danger">{status.error}</p> : null
  const engine = ENGINES.find((e) => e.id === form.engine)?.label
  return (
    <section className="space-y-2">
      <div className="flex items-center justify-between gap-3">
        <p className="min-w-0 truncate text-sm text-muted">
          {engine} · {form.host}/{form.database}
        </p>
        <button
          type="button"
          onClick={refresh}
          disabled={Boolean(status?.busy)}
          className="shrink-0 text-sm text-accent hover:underline disabled:opacity-40"
        >
          {status?.busy === 'refresh' ? 'Reading…' : 'Refresh schema'}
        </button>
      </div>
      <details className="rounded-lg border border-line px-3 py-2">
        <summary className="cursor-pointer text-sm">Connection details</summary>
        <form className="mt-3" onSubmit={save}>
          <ConnectForm
            form={form}
            onChange={setForm}
            savedPassword={form.savedPassword}
            test={(details) => testSavedConnection(id, details)}
          >
            <button
              type="submit"
              disabled={Boolean(status?.busy)}
              className="rounded-lg border border-line px-3 py-1.5 text-sm hover:border-faint disabled:opacity-40"
            >
              {status?.busy === 'save' ? 'Saving…' : 'Save connection'}
            </button>
          </ConnectForm>
        </form>
      </details>
      {status?.error && (
        <p role="alert" className="text-sm text-danger">
          {status.error}
        </p>
      )}
      {status?.info?.map((line) => (
        <p key={line} className="text-sm text-muted">
          {line}
        </p>
      ))}
    </section>
  )
}

// Name, notes and glossary for a database someone added; also where it is deleted.
export default function DatabaseNotes({ database, onClose, onChanged, onDeleted, canDraft, fresh = false }) {
  const [schema, setSchema] = useState(null)
  const [notes, setNotes] = useState(null)
  const [name, setName] = useState(database?.name ?? '')
  const [status, setStatus] = useState(null)
  const [version, setVersion] = useState(0) // bumped to read the tables again
  const id = database?.id

  useEffect(() => {
    if (!id) return
    setStatus(null)
    Promise.all([getSchema(id), getNotes(id)])
      .then(([s, n]) => {
        setSchema(s)
        setNotes((current) => (current && version > 0 ? current : n)) // keep unsaved edits
      })
      .catch((error) => setStatus({ error: error.message }))
  }, [id, version])
  useEffect(() => {
    setSchema(null)
    setNotes(null)
    setVersion(0)
  }, [id])
  useEffect(() => setName(database?.name ?? ''), [database?.name])

  const setTable = (table, change) =>
    setNotes((n) => {
      const current = n.tables[table] ?? { description: '', columns: {} }
      return { ...n, tables: { ...n.tables, [table]: change(current) } }
    })
  const setTerm = (index, change) =>
    setNotes((n) => ({ ...n, glossary: n.glossary.map((g, i) => (i === index ? { ...g, ...change } : g)) }))

  async function draft() {
    setStatus({ busy: 'draft' })
    try {
      setNotes(mergeDraft(notes, await draftNotes(id)))
      setStatus({ info: 'Draft added below. Check it, then save.' })
    } catch (error) {
      setStatus({ error: error.message })
    }
  }

  async function save(event) {
    event.preventDefault()
    setStatus({ busy: 'save' })
    try {
      if (name.trim() && name.trim() !== database.name) await renameDatabase(id, name.trim())
      setNotes(await saveNotes(id, notes))
      setStatus({ info: 'Saved.' })
      onChanged()
    } catch (error) {
      setStatus({ error: error.message })
    }
  }

  async function remove() {
    if (!window.confirm(`Delete ${database.name}, its chats and verified queries? This cannot be undone.`)) return
    try {
      await deleteDatabase(id)
      onDeleted(id)
    } catch (error) {
      setStatus({ error: error.message })
    }
  }

  const busy = Boolean(status?.busy)
  return (
    <Dialog open={Boolean(database)} onClose={onClose} label="Database notes" className="max-w-2xl">
      <DialogHeader title={database?.name ?? 'Database'} onClose={onClose} />
      {fresh && (
        <p className="text-sm text-muted">
          Added. Notes on what the data means help QueryMind answer better: write a few, or let the model draft them
          for you to check.
        </p>
      )}
      {fresh &&
        database.warnings?.map((warning) => (
          <p key={warning} className="text-sm text-muted">
            {warning}
          </p>
        ))}
      {database?.kind === 'connected' && (
        <ConnectionSection
          id={id}
          onChanged={() => {
            setVersion((v) => v + 1)
            onChanged()
          }}
        />
      )}
      {!notes && !status?.error && <p className="text-sm text-muted">Loading…</p>}
      {notes && schema && (
        <form className="space-y-5" onSubmit={save}>
          <label className="block space-y-1 text-sm">
            <span className="text-muted">Name</span>
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} className={field} />
          </label>
          <label className="block space-y-1 text-sm">
            <span className="text-muted">What is this data about?</span>
            <textarea
              rows={2}
              value={notes.description}
              onChange={(e) => setNotes({ ...notes, description: e.target.value })}
              className={field}
            />
          </label>
          <label className="block space-y-1 text-sm">
            <span className="text-muted">Example questions, one per line</span>
            <textarea
              rows={3}
              value={notes.examples.join('\n')}
              onChange={(e) => setNotes({ ...notes, examples: e.target.value.split('\n') })}
              className={field}
            />
          </label>

          <Section title="Tables and columns" hint="Explain codes, units and anything a name does not make clear.">
            {schema.tables.map((table) => {
              const info = notes.tables[table.name] ?? { description: '', columns: {} }
              return (
                <details key={table.name} className="rounded-lg border border-line px-3 py-2">
                  <summary className="cursor-pointer text-sm">
                    {table.name}{' '}
                    <span className="text-faint">
                      · {schema.rows_estimated ? 'about ' : ''}
                      {table.rows.toLocaleString('en-US')} rows · {table.columns.length} columns
                    </span>
                  </summary>
                  <div className="mt-3 space-y-2">
                    <input
                      aria-label={`${table.name} description`}
                      placeholder="What one row is"
                      value={info.description}
                      onChange={(e) => setTable(table.name, (t) => ({ ...t, description: e.target.value }))}
                      className={field}
                    />
                    {table.columns.map((column) => (
                      <label key={column.name} className="flex items-center gap-3 text-sm">
                        <span className="w-28 shrink-0 truncate font-mono text-xs sm:w-36" title={column.type}>
                          {column.name}
                        </span>
                        <input
                          aria-label={`${table.name}.${column.name} note`}
                          value={info.columns[column.name] ?? ''}
                          onChange={(e) =>
                            setTable(table.name, (t) => ({ ...t, columns: { ...t.columns, [column.name]: e.target.value } }))
                          }
                          className={`${box} min-w-0 flex-1 py-1.5`}
                        />
                      </label>
                    ))}
                  </div>
                </details>
              )
            })}
          </Section>

          <Section title="Glossary" hint='Business terms people use in questions, such as "revenue" or "active customer".'>
            {notes.glossary.map((term, index) => (
              <div key={index} className="flex gap-2">
                <input
                  aria-label="Term"
                  placeholder="Term"
                  value={term.term}
                  onChange={(e) => setTerm(index, { term: e.target.value })}
                  className={`${box} w-32 shrink-0 sm:w-40`}
                />
                <input
                  aria-label={`Definition of ${term.term || 'term'}`}
                  placeholder="What it means in this data"
                  value={term.definition}
                  onChange={(e) => setTerm(index, { definition: e.target.value })}
                  className={`${box} min-w-0 flex-1`}
                />
                <button
                  type="button"
                  aria-label={`Remove ${term.term || 'term'}`}
                  onClick={() => setNotes({ ...notes, glossary: notes.glossary.filter((_, i) => i !== index) })}
                  className="px-1 text-faint hover:text-fg"
                >
                  ×
                </button>
              </div>
            ))}
            <button
              type="button"
              onClick={() =>
                setNotes({
                  ...notes,
                  glossary: [...notes.glossary, { term: '', definition: '', aliases: [], sql: '', options: [] }],
                })
              }
              className="text-sm text-accent hover:underline"
            >
              Add a term
            </button>
          </Section>

          {status?.error && (
            <p role="alert" className="text-sm text-danger">
              {status.error}
            </p>
          )}
          {status?.info && <p className="text-sm text-muted">{status.info}</p>}
          <div className="flex flex-wrap items-center gap-3 border-t border-line pt-5">
            <button
              type="submit"
              disabled={busy}
              className="rounded-lg bg-accent px-4 py-1.5 text-sm font-medium text-on-accent hover:bg-accent-hover disabled:bg-line disabled:text-faint"
            >
              {status?.busy === 'save' ? 'Saving…' : 'Save'}
            </button>
            <button
              type="button"
              onClick={draft}
              disabled={busy || !canDraft}
              title={canDraft ? undefined : 'Add your own API key in Settings to draft notes'}
              className="rounded-lg border border-line px-3 py-1.5 text-sm hover:border-faint disabled:opacity-40"
            >
              {status?.busy === 'draft' ? 'Drafting…' : 'Draft with AI'}
            </button>
            <button type="button" onClick={remove} disabled={busy} className="ml-auto text-sm text-danger hover:underline">
              Delete database
            </button>
          </div>
        </form>
      )}
      {!notes && status?.error && (
        <p role="alert" className="text-sm text-danger">
          {status.error}
        </p>
      )}
    </Dialog>
  )
}
