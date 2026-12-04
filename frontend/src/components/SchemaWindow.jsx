import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'

import { forgetChoice, listChoices } from '../api.js'
import { currencySymbol } from '../format.js'
import { BOX, connections, endLabel, friendlyType, layoutMap, linkCurve, links, tableTitle } from '../schema.js'
import Icon from './Icon.jsx'
import ConfirmDialog from './ConfirmDialog.jsx'
import { Bar, Loading } from './Shimmer.jsx'
import Window, { BUTTON, FIELD, PRIMARY } from './Window.jsx'

const PAD = 24
const rowsText = (n, estimated) => `${estimated ? 'about ' : ''}${n.toLocaleString('en-US')} ${n === 1 ? 'row' : 'rows'}`

// What a box shows: the table's name, its row count and its whole description.
function BoxContent({ table, schema }) {
  return (
    <div className="flex flex-col justify-center px-3.5 py-3 text-left">
      <p className="flex items-center gap-1.5 text-sm font-medium text-fg">
        <Icon name="table" className="size-3.5 shrink-0 text-faint" />
        <span className="qm-fade-end min-w-0 flex-1">{tableTitle(table.name)}</span>
      </p>
      <p className="text-xs text-muted">{rowsText(table.rows, schema.rows_estimated)}</p>
      {table.description && <p className="mt-1 text-xs leading-snug text-faint">{table.description}</p>}
    </div>
  )
}

const LABEL = { height: 18, charWidth: 6.2, padding: 12 } // a line's column-name pill (monospace 10px)

// Tables as boxes joined by their links; a click on a box opens the table's card. Each line carries
// a tag with the column that joins the tables, sitting on the table that holds the column; hovering
// a table or a tag highlights its lines. Boxes grow to fit their descriptions: each one is measured
// once, in a hidden copy at the box's width, before the map is laid out.
function TableMap({ schema, found, onOpen }) {
  const measure = useRef(null)
  const [heights, setHeights] = useState({})
  useLayoutEffect(() => {
    const measured = {}
    for (const node of measure.current?.children ?? []) measured[node.dataset.table] = Math.ceil(node.offsetHeight)
    setHeights(measured)
  }, [schema])
  const layout = useMemo(() => layoutMap(schema.tables, found, heights), [schema, found, heights])
  const [hover, setHover] = useState(null) // a table's name, or a line's key while its tag is hovered
  const width = layout.width + PAD * 2
  const height = layout.height + PAD * 2
  const keyOf = (link) => `${link.from}.${link.column}`
  const lit = (link) => hover && (link.from === hover || link.to === hover || keyOf(link) === hover)
  // Each tag on its own table where the line comes in, clear of the boxes and earlier tags.
  const lines = useMemo(() => {
    const taken = Object.values(layout.boxes).map((b) => ({ x: b.x, y: b.y, width: BOX.width, height: b.height }))
    return found
      .filter((link) => layout.boxes[link.from] && layout.boxes[link.to])
      .map((link) => {
        const parts = linkCurve(layout, link)
        const size = { width: link.column.length * LABEL.charWidth + LABEL.padding, height: LABEL.height }
        const label = endLabel(parts, size, taken)
        taken.push(label)
        const path = parts.map(([a, b, c, d], i) => `${i ? '' : `M${a.x},${a.y} `}C${b.x},${b.y} ${c.x},${c.y} ${d.x},${d.y}`)
        return { link, path: path.join(' '), label }
      })
  }, [layout, found])
  return (
    <div className="relative overflow-auto rounded-xl border border-line bg-sunken/50">
      {/* Zero-size, so the hidden copies are measured without stretching or scrolling the frame. */}
      <div aria-hidden="true" className="invisible absolute top-0 left-0 size-0 overflow-hidden">
        <div ref={measure}>
          {schema.tables.map((table) => (
            <div key={table.name} data-table={table.name} style={{ width: BOX.width }}>
              <BoxContent table={table} schema={schema} />
            </div>
          ))}
        </div>
      </div>
      {/* Scales down to fit the window, but never below a readable size (phones scroll sideways). */}
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`Map of ${schema.tables.length} tables and how they connect`}
        style={{ width: '100%', maxWidth: width, minWidth: Math.min(width, 520) }}
        className="mx-auto block h-auto"
      >
        <g transform={`translate(${PAD},${PAD})`}>
          {lines.map(({ link, path }) => (
            <path
              key={`${link.from}.${link.column}`}
              d={path}
              fill="none"
              strokeWidth={lit(link) ? 2 : 1.4}
              className={lit(link) ? 'stroke-accent' : 'stroke-faint'}
            />
          ))}
          {schema.tables.map((table) => {
            const box = layout.boxes[table.name]
            return (
              <g
                key={table.name}
                transform={`translate(${box.x},${box.y})`}
                role="button"
                tabIndex={0}
                aria-label={`${tableTitle(table.name)}: ${rowsText(table.rows, schema.rows_estimated)}. Open its details`}
                onClick={() => onOpen(table.name)}
                onKeyDown={(event) => (event.key === 'Enter' || event.key === ' ') && onOpen(table.name)}
                onMouseEnter={() => setHover(table.name)}
                onMouseLeave={() => setHover(null)}
                className="cursor-pointer outline-none"
              >
                <rect
                  width={BOX.width}
                  height={box.height}
                  rx={12}
                  strokeWidth={hover === table.name ? 2 : 1}
                  className={`fill-surface ${hover === table.name ? 'stroke-accent' : 'stroke-line'}`}
                />
                <foreignObject x={0} y={0} width={BOX.width} height={box.height}>
                  <BoxContent table={table} schema={schema} />
                </foreignObject>
              </g>
            )
          })}
          {/* The column each line joins on, drawn last so no line or box covers it. */}
          {lines.map(({ link, label }) => (
            <g
              key={`label:${keyOf(link)}`}
              aria-hidden="true"
              onMouseEnter={() => setHover(keyOf(link))}
              onMouseLeave={() => setHover(null)}
            >
              <rect
                x={label.x}
                y={label.y}
                width={label.width}
                height={label.height}
                rx={label.height / 2}
                strokeWidth={1}
                className={`fill-surface ${lit(link) ? 'stroke-accent' : 'stroke-line'}`}
              />
              <text
                x={label.x + label.width / 2}
                y={label.y + label.height / 2}
                textAnchor="middle"
                dominantBaseline="central"
                className={`font-mono text-[10px] ${lit(link) ? 'fill-accent' : 'fill-muted'}`}
              >
                {link.column}
              </text>
            </g>
          ))}
        </g>
      </svg>
    </div>
  )
}

function TypeBadge({ column }) {
  const type = friendlyType(column)
  return (
    <span className="rounded-md bg-sunken px-1.5 py-0.5 text-[11px] text-muted" title={column.type || undefined}>
      {type}
    </span>
  )
}

// One table in plain words: what a row is, how it connects, and its columns.
function TableCard({ table, schema, found, focused }) {
  const sentences = connections(table.name, found)
  const linkOf = new Map(found.filter((l) => l.from === table.name).map((l) => [l.column, l]))
  return (
    <section
      id={`schema-table-${table.name}`}
      aria-label={tableTitle(table.name)}
      className={`scroll-mt-4 rounded-xl border p-4 ${focused ? 'border-accent' : 'border-line'}`}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="flex items-center gap-2 font-medium">
          <Icon name="table" className="size-4 text-faint" />
          {tableTitle(table.name)}
          <span className="font-mono text-xs font-normal text-faint">{table.name}</span>
        </h3>
        <span className="text-xs text-muted">{rowsText(table.rows, schema.rows_estimated)}</span>
      </div>
      {table.description && <p className="mt-1 text-sm text-muted">{table.description}</p>}
      {sentences.length > 0 && (
        <ul className="mt-3 space-y-1 text-sm">
          {sentences.map((sentence) => (
            <li key={sentence} className="flex items-start gap-2">
              <Icon name="link" className="mt-0.5 size-3.5 shrink-0 text-accent" />
              {sentence}
            </li>
          ))}
        </ul>
      )}
      <ul className="mt-3 divide-y divide-line rounded-lg border border-line text-sm">
        {table.columns.map((column) => {
          const link = linkOf.get(column.name)
          return (
            <li key={column.name} className="flex flex-wrap items-start gap-x-3 gap-y-1 px-3 py-2">
              <span className="min-w-36 font-mono text-xs leading-5">{column.name}</span>
              <span className="flex items-center gap-1.5">
                <TypeBadge column={column} />
                {column.primary_key && (
                  <span className="rounded-md bg-accent/10 px-1.5 py-0.5 text-[11px] text-accent">Unique key</span>
                )}
                {link && (
                  <span className="text-[11px] text-muted">
                    → {tableTitle(link.to)}
                    {link.inferred ? ' (matched by name)' : ''}
                  </span>
                )}
              </span>
              {column.note && <span className="w-full text-xs text-muted">{column.note}</span>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

const ICON_BUTTON = 'grid size-7 shrink-0 place-items-center rounded-md text-muted hover:bg-sunken hover:text-fg'

// Save and Cancel under an inline form; `busy` while saving.
function FormButtons({ busy, onCancel }) {
  return (
    <div className="flex justify-end gap-2">
      <button type="button" onClick={onCancel} className={BUTTON}>
        Cancel
      </button>
      <button type="submit" disabled={busy} className={PRIMARY}>
        {busy ? 'Saving…' : 'Save'}
      </button>
    </div>
  )
}

// The description, with a pencil to change it in place when the database is yours.
function Description({ text, editable, onSave }) {
  const [draft, setDraft] = useState(null)
  const [busy, setBusy] = useState(false)
  if (draft === null) {
    return (
      <span className="inline-flex items-baseline gap-1">
        {text ? <span>{text}</span> : editable && <span className="text-faint">No description</span>}
        {editable && (
          <button type="button" onClick={() => setDraft(text ?? '')} aria-label="Edit description" title="Edit description" className={`${ICON_BUTTON} size-6 self-center`}>
            <Icon name="edit" className="size-3.5" />
          </button>
        )}
      </span>
    )
  }
  return (
    <form
      className="mt-2 space-y-2"
      onSubmit={async (event) => {
        event.preventDefault()
        setBusy(true)
        if (await onSave(draft.trim())) setDraft(null)
        setBusy(false)
      }}
    >
      <label htmlFor="schema-description" className="sr-only">
        Description
      </label>
      <textarea
        id="schema-description"
        autoFocus
        rows={2}
        maxLength={2000}
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        className={FIELD}
      />
      <FormButtons busy={busy} onCancel={() => setDraft(null)} />
    </form>
  )
}

// "December 31, 2025" for "2025-12-31" (read as a calendar day, not a moment in some time zone).
const longDate = (day) =>
  new Date(`${day}T00:00:00`).toLocaleDateString('en-US', { year: 'numeric', month: 'long', day: 'numeric' })

// The date questions like "last month" are answered for: set when the data ends in the past, else
// the current date. A pencil changes it in place when the database is yours.
function ReferenceDate({ value, editable, onSave }) {
  const [draft, setDraft] = useState(null)
  const [busy, setBusy] = useState(false)
  async function save(day) {
    setBusy(true)
    if (await onSave(day)) setDraft(null)
    setBusy(false)
  }
  if (draft === null) {
    return (
      <span className="inline-flex items-baseline gap-1">
        <span>
          Today, for relative dates: <span className="text-fg">{value ? longDate(value) : 'the current date'}</span>
        </span>
        {editable && (
          <button
            type="button"
            onClick={() => setDraft(value ?? '')}
            aria-label="Edit the date for relative questions"
            title="Edit the date for relative questions"
            className={`${ICON_BUTTON} size-6 self-center`}
          >
            <Icon name="edit" className="size-3.5" />
          </button>
        )}
      </span>
    )
  }
  return (
    <form
      className="mt-2 space-y-2"
      onSubmit={(event) => {
        event.preventDefault()
        save(draft || null)
      }}
    >
      <label htmlFor="schema-today" className="block text-xs text-muted">
        Date for relative questions
      </label>
      <input id="schema-today" type="date" autoFocus value={draft} onChange={(event) => setDraft(event.target.value)} className={FIELD} />
      <div className="flex items-center justify-between gap-2">
        <button type="button" disabled={busy} onClick={() => save(null)} className={BUTTON}>
          Use the current date
        </button>
        <FormButtons busy={busy} onCancel={() => setDraft(null)} />
      </div>
    </form>
  )
}

// The currency of the data's money amounts ("INR (₹)"), used in answers. A pencil changes it in
// place when the database is yours; an empty code clears it.
function Currency({ value, editable, onSave }) {
  const [draft, setDraft] = useState(null)
  const [busy, setBusy] = useState(false)
  if (draft === null) {
    const symbol = value ? currencySymbol(value) : ''
    return (
      <span className="inline-flex items-baseline gap-1">
        <span>
          Money: <span className="text-fg">{value ? (symbol && symbol !== value ? `${value} (${symbol})` : value) : 'not set'}</span>
        </span>
        {editable && (
          <button type="button" onClick={() => setDraft(value ?? '')} aria-label="Edit the currency" title="Edit the currency" className={`${ICON_BUTTON} size-6 self-center`}>
            <Icon name="edit" className="size-3.5" />
          </button>
        )}
      </span>
    )
  }
  const code = draft.trim().toUpperCase()
  const valid = code === '' || (/^[A-Z]{3}$/.test(code) && currencySymbol(code) !== '')
  return (
    <form
      className="mt-2 space-y-2"
      onSubmit={async (event) => {
        event.preventDefault()
        if (!valid) return
        setBusy(true)
        if (await onSave(code || null)) setDraft(null)
        setBusy(false)
      }}
    >
      <label htmlFor="schema-currency" className="block text-xs text-muted">
        Currency code
      </label>
      <input
        id="schema-currency"
        autoFocus
        maxLength={3}
        placeholder="INR"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
        aria-invalid={!valid}
        aria-describedby="schema-currency-hint"
        className={`${FIELD} uppercase`}
      />
      <p id="schema-currency-hint" className={`text-xs ${valid ? 'text-faint' : 'text-danger'}`}>
        {valid ? 'Three letters, such as INR, USD or EUR. Leave empty if the data has no money.' : 'Not a currency code.'}
      </p>
      <FormButtons busy={busy} onCancel={() => setDraft(null)} />
    </form>
  )
}

// One definition being written or changed: the term and what it means.
function DefinitionForm({ entry, onSave, onCancel }) {
  const [term, setTerm] = useState(entry?.term ?? '')
  const [meaning, setMeaning] = useState(entry?.definition ?? '')
  const [busy, setBusy] = useState(false)
  return (
    <form
      className="space-y-2 px-4 py-3"
      onSubmit={async (event) => {
        event.preventDefault()
        if (!term.trim() || !meaning.trim()) return
        setBusy(true)
        const saved = await onSave({ term: term.trim(), definition: meaning.trim() })
        setBusy(false)
        if (saved) onCancel()
      }}
    >
      <label className="block text-xs text-muted">
        Term
        <input autoFocus value={term} maxLength={100} onChange={(event) => setTerm(event.target.value)} className={`${FIELD} mt-1`} />
      </label>
      <label className="block text-xs text-muted">
        Meaning
        <textarea rows={2} value={meaning} maxLength={1000} onChange={(event) => setMeaning(event.target.value)} className={`${FIELD} mt-1`} />
      </label>
      <FormButtons busy={busy} onCancel={onCancel} />
    </form>
  )
}

// The schema in a window like Settings: a map of the tables, a card per table, and definitions.
// When the database is yours (`onSaveNotes`), its description and definitions can be changed here:
// `onSaveNotes(change)` applies `change(notes)` to the saved notes and resolves to true when saved.
export default function SchemaWindow({ open, onClose, schema, name = null, onSaveNotes = null }) {
  const editable = Boolean(onSaveNotes)
  const [editing, setEditing] = useState(null) // the term being changed, or '' for a new one
  const [error, setError] = useState(null)
  const [deleting, setDeleting] = useState(null) // the term waiting for "Delete definition?"
  const [choices, setChoices] = useState([]) // your saved choices for this database's ambiguous terms
  const asksAbout = schema?.glossary?.some((g) => g.options?.length) ?? false
  const database = schema?.name ?? null
  useEffect(() => {
    if (!open || !asksAbout || !database) return undefined
    let current = true
    listChoices(database)
      .then((found) => current && setChoices(found))
      .catch(() => {}) // the definitions still show; only the saved choices stay away
    return () => {
      current = false
    }
  }, [open, asksAbout, database])
  const savedFor = (term) => choices.find((c) => c.term.toLowerCase() === term.toLowerCase())
  async function forget(id) {
    try {
      await forgetChoice(id)
      setChoices((list) => list.filter((c) => c.id !== id))
    } catch (problem) {
      setError(problem.message)
    }
  }

  async function saveNotes(change) {
    setError(null)
    try {
      await onSaveNotes(change)
      return true
    } catch (problem) {
      setError(problem.message)
      return false
    }
  }

  const sameTerm = (a, b) => a.toLowerCase() === b.toLowerCase()
  const saveDefinition = (original) => (entry) =>
    saveNotes((notes) => {
      const others = notes.glossary.filter((g) => !sameTerm(g.term, original ?? entry.term))
      const kept = notes.glossary.find((g) => original && sameTerm(g.term, original))
      const updated = { aliases: [], sql: '', options: [], ...kept, ...entry }
      const at = notes.glossary.findIndex((g) => original && sameTerm(g.term, original))
      const glossary = [...others]
      glossary.splice(at < 0 ? glossary.length : at, 0, updated)
      return { ...notes, glossary }
    })
  const removeDefinition = (term) => saveNotes((notes) => ({ ...notes, glossary: notes.glossary.filter((g) => !sameTerm(g.term, term)) }))
  const [tab, setTab] = useState('map')
  const [focused, setFocused] = useState(null)
  const found = useMemo(() => (schema ? links(schema) : []), [schema])
  useEffect(() => {
    if (!open) {
      setTab('map')
      setFocused(null)
      setEditing(null)
      setError(null)
      setDeleting(null)
    }
  }, [open])
  useEffect(() => {
    if (tab === 'tables' && focused) {
      document.getElementById(`schema-table-${focused}`)?.scrollIntoView?.({ block: 'start' })
    }
  }, [tab, focused])

  const tabs = [
    { id: 'map', label: 'Map', icon: 'map' },
    { id: 'tables', label: 'Tables', icon: 'table' },
    ...(schema?.glossary?.length || editable ? [{ id: 'definitions', label: 'Definitions', icon: 'book' }] : []),
  ]
  const totalRows = schema?.tables.reduce((sum, t) => sum + t.rows, 0) ?? 0

  return (
    <>
      <Window open={open} onClose={onClose} title="Schema" closeLabel="Close schema" tabs={tabs} tab={tab} onTab={setTab} size="wide">
        {(active) =>
          !schema ? (
            // Shaped like the map: the summary line, then table boxes.
            <Loading label="Loading the schema" className="space-y-4">
              <Bar className="h-3.5 w-2/3" />
              <div className="grid gap-3 sm:grid-cols-3">
                {Array.from({ length: 6 }, (_, i) => (
                  <Bar key={i} className="h-24 w-full rounded-lg" />
                ))}
              </div>
            </Loading>
          ) : (
            <>
              {active === 'map' && (
                <div className="qm-fade-in space-y-4">
                  <div className="text-sm text-muted">
                    <p>
                      <span className="font-medium text-fg">{name ?? schema.name}</span> · {schema.tables.length}{' '}
                      {schema.tables.length === 1 ? 'table' : 'tables'} · {rowsText(totalRows, schema.rows_estimated)}
                    </p>
                    {(schema.description || editable) && (
                      <div className="mt-1">
                        <Description
                          text={schema.description}
                          editable={editable}
                          onSave={(description) => saveNotes((notes) => ({ ...notes, description }))}
                        />
                      </div>
                    )}
                    {(schema.currency || editable) && (
                      <div className="mt-1">
                        <Currency
                          value={schema.currency}
                          editable={editable}
                          onSave={(currency) => saveNotes((notes) => ({ ...notes, currency }))}
                        />
                      </div>
                    )}
                    {(schema.today || editable) && (
                      <div className="mt-1">
                        <ReferenceDate
                          value={schema.today}
                          editable={editable}
                          onSave={(today) => saveNotes((notes) => ({ ...notes, today }))}
                        />
                      </div>
                    )}
                  </div>
                  <TableMap
                    schema={schema}
                    found={found}
                    onOpen={(name) => {
                      setFocused(name)
                      setTab('tables')
                    }}
                  />
                </div>
              )}
              {active === 'tables' && (
                <div className="space-y-4">
                  {schema.tables.map((table) => (
                    <TableCard key={table.name} table={table} schema={schema} found={found} focused={focused === table.name} />
                  ))}
                </div>
              )}
              {active === 'definitions' && (
                <div className="space-y-2">
                  <p className="mb-4 text-sm text-muted">
                    What these words mean in this data. QueryMind uses them when it writes queries.
                  </p>
                  {(schema.glossary.length > 0 || editing === '') && (
                    <dl className="divide-y divide-line rounded-xl border border-line">
                      {schema.glossary.map((entry) =>
                        editing === entry.term ? (
                          <DefinitionForm key={entry.term} entry={entry} onSave={saveDefinition(entry.term)} onCancel={() => setEditing(null)} />
                        ) : (
                          <div key={entry.term} className="group flex items-start gap-2 px-4 py-3">
                            <div className="min-w-0 flex-1">
                              <dt className="text-sm font-medium capitalize">{entry.term}</dt>
                              <dd className="mt-0.5 text-sm text-muted">{entry.definition}</dd>
                              {entry.aliases?.length > 0 && (
                                <dd className="mt-1 text-xs text-faint">Also called: {entry.aliases.join(', ')}</dd>
                              )}
                              {entry.options?.length > 0 &&
                                (savedFor(entry.term) ? (
                                  <dd className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-muted">
                                    Your saved choice: {savedFor(entry.term).choice}
                                    <button
                                      type="button"
                                      onClick={() => forget(savedFor(entry.term).id)}
                                      aria-label={`Forget your saved choice for ${entry.term}`}
                                      className="text-accent hover:underline"
                                    >
                                      Forget
                                    </button>
                                  </dd>
                                ) : (
                                  <dd className="mt-1 text-xs text-faint">
                                    QueryMind asks which of {entry.options.join(' or ')} you mean.
                                  </dd>
                                ))}
                            </div>
                            {editable && (
                              <div className="flex opacity-0 transition-opacity group-hover:opacity-100 focus-within:opacity-100 [@media(hover:none)]:opacity-100">
                                <button type="button" onClick={() => setEditing(entry.term)} aria-label={`Edit ${entry.term}`} title="Edit" className={ICON_BUTTON}>
                                  <Icon name="edit" className="size-3.5" />
                                </button>
                                <button
                                  type="button"
                                  onClick={() => setDeleting(entry.term)}
                                  aria-label={`Delete ${entry.term}`}
                                  title="Delete"
                                  className={`${ICON_BUTTON} hover:text-danger`}
                                >
                                  <Icon name="trash" className="size-3.5" />
                                </button>
                              </div>
                            )}
                          </div>
                        ),
                      )}
                      {editing === '' && <DefinitionForm onSave={saveDefinition(null)} onCancel={() => setEditing(null)} />}
                    </dl>
                  )}
                  {schema.glossary.length === 0 && editing !== '' && (
                    <p className="text-sm text-faint">No definitions yet.</p>
                  )}
                  {editable && editing !== '' && (
                    <button type="button" onClick={() => setEditing('')} className={`${BUTTON} mt-2 inline-flex items-center gap-1.5`}>
                      <Icon name="plus" className="size-3.5" />
                      Add definition
                    </button>
                  )}
                </div>
              )}
              {error && (
                <p role="alert" className="mt-3 text-sm text-danger">
                  {error}
                </p>
              )}
            </>
          )
        }
      </Window>
      <ConfirmDialog
        open={Boolean(deleting)}
        title="Delete definition?"
        action="Delete"
        onCancel={() => setDeleting(null)}
        onConfirm={() => {
          removeDefinition(deleting)
          setDeleting(null)
        }}
      >
        <p>“{deleting}” will be removed from this database&apos;s definitions.</p>
      </ConfirmDialog>
    </>
  )
}
