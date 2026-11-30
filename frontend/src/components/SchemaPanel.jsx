import Icon from './Icon.jsx'

// Tables, columns and business definitions: a column on wide screens, a drawer on smaller ones.
export default function SchemaPanel({ schema, onClose }) {
  return (
    <>
      <div aria-hidden="true" onClick={onClose} className="fixed inset-0 z-30 bg-black/30 xl:hidden" />
      <aside
        aria-label="Database schema"
        className="fixed inset-y-0 right-0 z-40 w-full max-w-sm overflow-y-auto border-l border-line bg-surface p-5 text-sm xl:static xl:z-auto xl:w-80 xl:max-w-none"
      >
        <div className="mb-4 flex items-center justify-between">
          <h2 className="font-medium">{schema ? schema.name : 'Schema'}</h2>
          <button type="button" onClick={onClose} aria-label="Close schema" className="text-muted hover:text-fg">
            <Icon name="close" />
          </button>
        </div>
        {!schema && <p className="text-muted">Loading…</p>}
        {schema?.description && <p className="mb-4 text-muted">{schema.description}</p>}
        {schema?.tables.map((table) => (
          <details key={table.name} className="mb-2">
            <summary className="cursor-pointer">
              {table.name} <span className="text-faint">· {schema.rows_estimated ? 'about ' : ''}
              {table.rows.toLocaleString('en-US')} rows</span>
            </summary>
            {table.description && <p className="mt-1 text-muted">{table.description}</p>}
            <ul className="mt-1 space-y-1 pl-3">
              {table.columns.map((column) => (
                <li key={column.name}>
                  <span className="font-mono text-xs">{column.name}</span>{' '}
                  <span className="text-xs text-faint">{column.type}</span>
                  {column.note && <span className="block text-xs text-muted">{column.note}</span>}
                </li>
              ))}
            </ul>
          </details>
        ))}
        {schema?.glossary.length > 0 && (
          <>
            <h3 className="mt-6 mb-2 font-medium">Definitions</h3>
            <dl className="space-y-2">
              {schema.glossary.map((entry) => (
                <div key={entry.term}>
                  <dt>{entry.term}</dt>
                  <dd className="text-muted">{entry.definition}</dd>
                </div>
              ))}
            </dl>
          </>
        )}
      </aside>
    </>
  )
}
