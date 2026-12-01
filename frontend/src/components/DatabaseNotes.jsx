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
import Dialog from './Dialog.jsx'
import Icon from './Icon.jsx'
import Window, { BUTTON, FIELD, Group, Note, PRIMARY, Row } from './Window.jsx'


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

  async function save() {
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

  if (!form) return status?.error ? <p className="text-sm text-danger">{status.error}</p> : <p className="text-sm text-muted">Loading…</p>
  const engine = ENGINES.find((e) => e.id === form.engine)?.label
  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3 rounded-lg bg-sunken px-3 py-2.5">
        <p className="min-w-0 truncate text-sm text-muted">
          {engine} · {form.host}/{form.database}
        </p>
        <button type="button" onClick={refresh} disabled={Boolean(status?.busy)} className={`${BUTTON} shrink-0`}>
          {status?.busy === 'refresh' ? 'Reading…' : 'Refresh schema'}
        </button>
      </div>
      <form onSubmit={save}>
        <ConnectForm
          form={form}
          onChange={setForm}
          savedPassword={form.savedPassword}
          test={(details) => testSavedConnection(id, details)}
        >
          <div className="flex justify-end">
            <button type="submit" disabled={Boolean(status?.busy)} className={PRIMARY}>
              {status?.busy === 'save' ? 'Saving…' : 'Save connection'}
            </button>
          </div>
        </ConnectForm>
      </form>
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
    </div>
  )
}

export default function DatabaseNotes({ database, onClose, onChanged, onDeleted, canDraft, fresh = false }) {
  const [schema, setSchema] = useState(null)
  const [notes, setNotes] = useState(null)
  const [name, setName] = useState(database?.name ?? '')
  const [status, setStatus] = useState(null)
  const [version, setVersion] = useState(0) // bumped to read the tables again
  const [tab, setTab] = useState('about')
  const [deleting, setDeleting] = useState(false)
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
    setTab('about')
    setDeleting(false)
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
      setStatus({ info: 'Draft added to the empty fields. Check each tab, then save.' })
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
    try {
      await deleteDatabase(id)
      setDeleting(false)
      onDeleted(id)
    } catch (error) {
      setDeleting(false)
      setStatus({ error: error.message })
    }
  }

  const busy = Boolean(status?.busy)
  const tabs = [
    { id: 'about', label: 'About', icon: 'info' },
    { id: 'tables', label: 'Tables & columns', icon: 'table' },
    { id: 'glossary', label: 'Glossary', icon: 'book' },
    ...(database?.kind === 'connected' ? [{ id: 'connection', label: 'Connection', icon: 'database' }] : []),
  ]
  const ready = notes && schema

  return (
    <Window
      open={Boolean(database)}
      onClose={onClose}
      title={database?.name ?? 'Database'}
      label="Database notes"
      closeLabel="Close notes"
      tabs={tabs}
      tab={tab}
      onTab={setTab}
      footer={(active) =>
        active !== 'connection' &&
        ready && (
          <div className="flex flex-wrap items-center gap-3 border-t border-line px-6 py-3">
            <span className="min-w-0 flex-1 text-sm">
              {status?.error && (
                <span role="alert" className="text-danger">
                  {status.error}
                </span>
              )}
              {status?.info && <span className="text-muted">{status.info}</span>}
            </span>
            <button
              type="button"
              onClick={draft}
              disabled={busy || !canDraft}
              title={canDraft ? 'Fill empty fields with a draft to check' : 'Add your own API key in Settings to draft notes'}
              className={BUTTON}
            >
              {status?.busy === 'draft' ? 'Drafting…' : 'Draft with AI'}
            </button>
            <button type="button" onClick={save} disabled={busy} className={PRIMARY}>
              {status?.busy === 'save' ? 'Saving…' : 'Save'}
            </button>
          </div>
        )
      }
    >
      {(active) => {
        if (active === 'connection') {
          return (
            <ConnectionSection
              id={id}
              onChanged={() => {
                setVersion((v) => v + 1)
                onChanged()
              }}
            />
          )
        }
        if (!ready) {
          return status?.error ? (
            <p role="alert" className="text-sm text-danger">
              {status.error}
            </p>
          ) : (
            <p className="text-sm text-muted">Loading…</p>
          )
        }
        if (active === 'tables') {
          return (
            <div className="space-y-4">
              <p className="text-sm text-muted">Explain codes, units and anything a name does not make clear.</p>
              {schema.tables.map((table) => {
                const info = notes.tables[table.name] ?? { description: '', columns: {} }
                return (
                  <section key={table.name} aria-label={table.name} className="rounded-xl border border-line p-4">
                    <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2">
                      <h3 className="font-mono text-sm font-medium">{table.name}</h3>
                      <span className="text-xs text-muted">
                        {schema.rows_estimated ? 'about ' : ''}
                        {table.rows.toLocaleString('en-US')} rows · {table.columns.length} columns
                      </span>
                    </div>
                    <input
                      aria-label={`${table.name} description`}
                      placeholder="What one row is"
                      value={info.description}
                      onChange={(e) => setTable(table.name, (t) => ({ ...t, description: e.target.value }))}
                      className={FIELD}
                    />
                    <div className="mt-3 divide-y divide-line rounded-lg border border-line">
                      {table.columns.map((column) => (
                        <label key={column.name} className="flex items-center gap-3 px-3 py-1.5 text-sm">
                          <span className="w-32 shrink-0 truncate font-mono text-xs sm:w-40" title={column.type}>
                            {column.name}
                          </span>
                          <input
                            aria-label={`${table.name}.${column.name} note`}
                            placeholder="Add a note"
                            value={info.columns[column.name] ?? ''}
                            onChange={(e) =>
                              setTable(table.name, (t) => ({ ...t, columns: { ...t.columns, [column.name]: e.target.value } }))
                            }
                            className="min-w-0 flex-1 bg-transparent py-1 outline-none placeholder:text-faint"
                          />
                        </label>
                      ))}
                    </div>
                  </section>
                )
              })}
            </div>
          )
        }
        if (active === 'glossary') {
          return (
            <div className="space-y-3">
              <p className="text-sm text-muted">
                Business terms people use in questions, such as &quot;revenue&quot; or &quot;active customer&quot;.
              </p>
              {notes.glossary.map((term, index) => (
                <div key={index} className="flex gap-2">
                  <input
                    aria-label="Term"
                    placeholder="Term"
                    value={term.term}
                    onChange={(e) => setTerm(index, { term: e.target.value })}
                    className={`${FIELD} w-36 shrink-0 sm:w-44`}
                  />
                  <input
                    aria-label={`Definition of ${term.term || 'term'}`}
                    placeholder="What it means in this data"
                    value={term.definition}
                    onChange={(e) => setTerm(index, { definition: e.target.value })}
                    className={`${FIELD} min-w-0 flex-1`}
                  />
                  <button
                    type="button"
                    aria-label={`Remove ${term.term || 'term'}`}
                    title="Remove"
                    onClick={() => setNotes({ ...notes, glossary: notes.glossary.filter((_, i) => i !== index) })}
                    className="grid size-9 shrink-0 place-items-center rounded-lg text-faint hover:bg-sunken hover:text-danger"
                  >
                    <Icon name="trash" className="size-4" />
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
                className={`${BUTTON} flex items-center gap-1.5`}
              >
                <Icon name="plus" className="size-4" />
                Add a term
              </button>
            </div>
          )
        }
        return (
          <>
            {fresh && (
              <div className="mb-6 space-y-2">
                <Note>
                  Added. Notes on what the data means help QueryMind answer better: write a few, or let the model draft
                  them for you to check.
                </Note>
                {database.warnings?.map((warning) => (
                  <p key={warning} className="text-sm text-warn">
                    {warning}
                  </p>
                ))}
              </div>
            )}
            <Group title="About this data">
              <Row label="Name" htmlFor="notes-name" description="Shown in the sidebar.">
                <input
                  id="notes-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  maxLength={100}
                  className={`${FIELD} sm:w-72`}
                />
              </Row>
              <Row label="What is this data about?" htmlFor="notes-description" description="One or two sentences.">
                <textarea
                  id="notes-description"
                  rows={2}
                  value={notes.description}
                  onChange={(e) => setNotes({ ...notes, description: e.target.value })}
                  className={`${FIELD} sm:w-72`}
                />
              </Row>
              <Row
                label="Example questions, one per line"
                htmlFor="notes-examples"
                description="Shown as cards when a new chat starts."
              >
                <textarea
                  id="notes-examples"
                  rows={3}
                  value={notes.examples.join('\n')}
                  onChange={(e) => setNotes({ ...notes, examples: e.target.value.split('\n') })}
                  className={`${FIELD} sm:w-72`}
                />
              </Row>
            </Group>
            <Group title="Danger zone">
              <Row label="Delete database" description="Removes it with its chats and verified queries.">
                <button
                  type="button"
                  onClick={() => setDeleting(true)}
                  disabled={busy}
                  className="rounded-lg border border-danger/40 px-3 py-1.5 text-sm text-danger hover:bg-danger/10"
                >
                  Delete database
                </button>
              </Row>
            </Group>
            <Dialog open={deleting} onClose={() => setDeleting(false)} label="Delete database?" className="max-w-sm">
              <h2 className="font-medium">Delete database?</h2>
              <p className="text-sm text-muted">
                “{database?.name}” will be deleted for good, with its chats and verified queries.
              </p>
              <div className="flex justify-end gap-2">
                <button type="button" onClick={() => setDeleting(false)} className={BUTTON}>
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={remove}
                  className="rounded-lg bg-danger px-4 py-1.5 text-sm font-medium text-white hover:opacity-90"
                >
                  Delete
                </button>
              </div>
            </Dialog>
          </>
        )
      }}
    </Window>
  )
}
