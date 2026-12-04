import { useMemo, useState } from 'react'

import { columnFormatter, columnLabel, compareValues, isNumber } from '../format.js'
import Icon from './Icon.jsx'

// The result rows, scrollable with a sticky header. Click a header to sort; click again to reverse.
// The Index column numbers the rows as shown (1, 2, 3… also after sorting); it is not part of the data.
// With `drill` ({name(row), pick(row, event)}), each row named by `name` ends with an "Ask about" button.
// `currency` (an ISO code) is shown on money columns.
export default function ResultTable({ columns, rows, currency = null, drill = null }) {
  const [sort, setSort] = useState(null) // {index, direction}
  const numeric = columns.map((_, i) => rows.some((row) => isNumber(row[i])))
  const formats = useMemo(
    () => columns.map((name, i) => columnFormatter(rows.map((row) => row[i]), name, currency)),
    [columns, rows, currency],
  )

  const sorted = useMemo(() => {
    if (!sort) return rows
    const factor = sort.direction === 'asc' ? 1 : -1
    const empty = (value) => value === null || value === undefined
    return [...rows].sort((a, b) => {
      const x = a[sort.index]
      const y = b[sort.index]
      // Empty values stay last in both directions.
      return empty(x) || empty(y) ? compareValues(x, y) : factor * compareValues(x, y)
    })
  }, [rows, sort])

  function toggle(index) {
    setSort((current) => {
      if (current?.index !== index) return { index, direction: 'asc' }
      return current.direction === 'asc' ? { index, direction: 'desc' } : null
    })
  }

  if (rows.length === 0) return <p className="text-sm text-muted">No rows.</p>
  return (
    <div className="max-h-[28rem] overflow-auto rounded-lg border border-line">
      <table className="w-full text-sm">
        <thead className="sticky top-0 bg-surface text-muted shadow-[0_1px_0_var(--color-line)]">
          <tr>
            <th scope="col" className="w-px px-3 py-2 text-left font-medium whitespace-nowrap text-faint">
              Index
            </th>
            {columns.map((column, i) => {
              const active = sort?.index === i
              return (
                <th
                  key={column}
                  scope="col"
                  aria-sort={active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none'}
                  className={`px-3 py-2 font-medium whitespace-nowrap ${numeric[i] ? 'text-right' : 'text-left'}`}
                >
                  <button type="button" onClick={() => toggle(i)} title={column} className="hover:text-fg">
                    {columnLabel(column)}
                    <span aria-hidden="true" className="ml-1 inline-block w-2 text-faint">
                      {active ? (sort.direction === 'asc' ? '↑' : '↓') : ''}
                    </span>
                  </button>
                </th>
              )
            })}
            {drill && (
              <th scope="col" className="w-px px-1">
                <span className="sr-only">Ask about a row</span>
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {sorted.map((row, r) => (
            <tr key={r} className="group/row border-t border-line hover:bg-sunken/70">
              <th scope="row" className="px-3 py-1.5 text-left font-normal text-faint tabular-nums">
                {r + 1}
              </th>
              {row.map((value, i) => (
                <td key={i} className={`px-3 py-1.5 ${numeric[i] ? 'text-right tabular-nums' : ''}`}>
                  {formats[i](value)}
                </td>
              ))}
              {drill && <DrillCell row={row} drill={drill} />}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// The end of a row: a button that opens questions about it (shown on hover, always on touch screens).
function DrillCell({ row, drill }) {
  const name = drill.name(row)
  return (
    <td className="px-1 py-1 text-right">
      {name && (
        <button
          type="button"
          onClick={(event) => drill.pick(row, event)}
          aria-label={`Ask about ${name}`}
          title={`Ask about ${name}`}
          className="grid size-6 place-items-center rounded-md text-muted opacity-0 group-hover/row:opacity-100 hover:bg-selected hover:text-fg focus:opacity-100 [@media(hover:none)]:opacity-100"
        >
          <Icon name="chat" className="size-3.5" />
        </button>
      )}
    </td>
  )
}
