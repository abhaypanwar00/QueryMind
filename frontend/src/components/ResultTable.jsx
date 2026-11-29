import { useState } from 'react'

import { formatValue, isNumber } from '../format.js'

const PREVIEW_ROWS = 10

export default function ResultTable({ columns, rows, truncated }) {
  const [expanded, setExpanded] = useState(false)
  const shown = expanded ? rows : rows.slice(0, PREVIEW_ROWS)
  const numeric = columns.map((_, i) => rows.some((row) => isNumber(row[i])))

  if (rows.length === 0) return <p className="text-sm text-neutral-500">No rows.</p>
  return (
    <div className="space-y-1">
      <div className="overflow-x-auto rounded-lg border border-neutral-200">
        <table className="w-full text-sm">
          <thead className="border-b border-neutral-200 text-neutral-500">
            <tr>
              {columns.map((column, i) => (
                <th
                  key={column}
                  scope="col"
                  className={`px-3 py-2 font-medium ${numeric[i] ? 'text-right' : 'text-left'}`}
                >
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((row, r) => (
              <tr key={r} className="border-b border-neutral-100 last:border-0">
                {row.map((value, i) => (
                  <td
                    key={i}
                    className={`px-3 py-1.5 ${numeric[i] ? 'text-right tabular-nums' : ''}`}
                  >
                    {formatValue(value)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-neutral-500">
        {rows.length} {rows.length === 1 ? 'row' : 'rows'}
        {truncated && ' (first rows only)'}
        {rows.length > PREVIEW_ROWS && (
          <button
            type="button"
            onClick={() => setExpanded(!expanded)}
            className="ml-2 text-blue-600 hover:underline"
          >
            {expanded ? 'Show fewer' : 'Show all'}
          </button>
        )}
      </p>
    </div>
  )
}
