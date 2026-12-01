import { useEffect, useId, useRef, useState } from 'react'

import Icon from './Icon.jsx'

const SEARCH_FROM = 9 // show a search box when there are more databases than fit comfortably

// "7 tables · Demo", "1 table · Uploaded", "MySQL · Connected".
export function databaseDetail(db, demo) {
  const tables = `${db.tables} ${db.tables === 1 ? 'table' : 'tables'}`
  if (db.kind === 'connected') return `${db.engine ?? 'Live'} · Connected`
  if (db.kind === 'uploaded') return `${tables} · Uploaded`
  return demo ? `${tables} · Demo` : tables
}

// The database the chats below it belong to, with a list to switch to another or add one.
export default function DatabasePicker({ databases, database, onSelect, onAdd, demo = false }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const box = useRef(null)
  const button = useRef(null)
  const listId = useId()
  const current = databases.find((db) => db.id === database)

  useEffect(() => {
    if (!open) return
    const outside = (event) => box.current && !box.current.contains(event.target) && setOpen(false)
    document.addEventListener('mousedown', outside)
    return () => document.removeEventListener('mousedown', outside)
  }, [open])

  function close() {
    setOpen(false)
    setQuery('')
    button.current?.focus()
  }

  const needle = query.trim().toLowerCase()
  const shown = needle ? databases.filter((db) => db.name.toLowerCase().includes(needle)) : databases

  return (
    <div
      ref={box}
      className="relative"
      onKeyDown={(event) => {
        if (event.key === 'Escape' && open) {
          event.stopPropagation()
          close()
        }
      }}
    >
      <button
        ref={button}
        type="button"
        onClick={() => setOpen(!open)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-label={`Database: ${current?.name ?? 'none'}. Change database`}
        className="flex w-full items-center gap-2.5 rounded-lg border border-line bg-surface px-2.5 py-2 text-left hover:border-faint"
      >
        <span className="grid size-8 shrink-0 place-items-center rounded-md bg-sunken text-muted">
          <Icon name="database" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">{current?.name ?? 'Choose a database'}</span>
          {current && <span className="block truncate text-xs text-muted">{databaseDetail(current, demo)}</span>}
        </span>
        <Icon name="updown" className="size-4 shrink-0 text-faint" />
      </button>

      {open && (
        <div className="absolute inset-x-0 top-full z-50 mt-1 overflow-hidden rounded-lg border border-line bg-surface shadow-lg">
          {databases.length >= SEARCH_FROM && (
            <label className="flex items-center gap-2 border-b border-line px-3 py-2 text-sm">
              <Icon name="search" className="size-4 text-faint" />
              <input
                autoFocus
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder="Find a database"
                aria-label="Find a database"
                className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-faint"
              />
            </label>
          )}
          <ul id={listId} role="listbox" aria-label="Databases" className="max-h-72 overflow-y-auto p-1">
            {shown.map((db) => (
              <li key={db.id} role="none">
                <button
                  type="button"
                  role="option"
                  aria-selected={db.id === database}
                  autoFocus={db.id === database && databases.length < SEARCH_FROM}
                  onClick={() => {
                    onSelect(db.id)
                    close()
                  }}
                  className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left hover:bg-sunken focus:bg-sunken focus:outline-none"
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-sm">{db.name}</span>
                    <span className="block truncate text-xs text-muted">{databaseDetail(db, demo)}</span>
                  </span>
                  {db.id === database && <Icon name="check" className="size-4 shrink-0 text-accent" />}
                </button>
              </li>
            ))}
            {shown.length === 0 && (
              <li role="none" className="px-2 py-1.5 text-sm text-muted">
                No database matches.
              </li>
            )}
          </ul>
          {onAdd && (
            <button
              type="button"
              onClick={() => {
                close()
                onAdd()
              }}
              className="flex w-full items-center gap-2 border-t border-line px-3 py-2 text-left text-sm text-muted hover:bg-sunken hover:text-fg"
            >
              <Icon name="plus" className="size-4" />
              Add database
            </button>
          )}
        </div>
      )}
    </div>
  )
}
