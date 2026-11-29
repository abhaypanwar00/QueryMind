// Tables, columns and business definitions of the current database.
export default function SchemaPanel({ schema, onClose }) {
  return (
    <aside
      aria-label="Database schema"
      className="fixed inset-y-0 right-0 z-20 w-full max-w-sm overflow-y-auto border-l border-neutral-200 bg-white p-5 text-sm"
    >
      <div className="mb-4 flex items-center justify-between">
        <h2 className="font-medium">{schema ? schema.name : 'Schema'}</h2>
        <button type="button" onClick={onClose} className="text-neutral-500 hover:text-neutral-900">
          Close
        </button>
      </div>
      {!schema && <p className="text-neutral-500">Loading…</p>}
      {schema?.description && <p className="mb-4 text-neutral-500">{schema.description}</p>}
      {schema?.tables.map((table) => (
        <details key={table.name} className="mb-2">
          <summary className="cursor-pointer">
            {table.name}{' '}
            <span className="text-neutral-500">· {table.rows.toLocaleString('en-US')} rows</span>
          </summary>
          {table.description && <p className="mt-1 text-neutral-500">{table.description}</p>}
          <ul className="mt-1 space-y-0.5 pl-3">
            {table.columns.map((column) => (
              <li key={column.name}>
                <span className="font-mono text-xs">{column.name}</span>{' '}
                <span className="text-xs text-neutral-400">{column.type}</span>
                {column.note && <span className="block text-xs text-neutral-500">{column.note}</span>}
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
                <dd className="text-neutral-500">{entry.definition}</dd>
              </div>
            ))}
          </dl>
        </>
      )}
    </aside>
  )
}
