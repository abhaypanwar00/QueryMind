import { useEffect, useRef } from 'react'
import { createPortal } from 'react-dom'

import { columnFormatter, columnLabel } from '../format.js'

// What "PDF (print)" prints, on a plain white page that only exists while printing (see .qm-print
// in index.css): a small header line, then `children`. The print dialog opens at once.
export function PrintSheet({ database, onDone, children }) {
  // Printing starts once, however often the page around it re-renders meanwhile.
  const finished = useRef(onDone)
  finished.current = onDone
  useEffect(() => {
    document.body.classList.add('qm-printing')
    const done = () => finished.current()
    window.addEventListener('afterprint', done)
    const timer = setTimeout(() => window.print?.(), 50)
    return () => {
      clearTimeout(timer)
      window.removeEventListener('afterprint', done)
      document.body.classList.remove('qm-printing')
    }
  }, [])
  return createPortal(
    <div className="qm-print bg-white p-8 text-sm text-black">
      <p className="text-xs text-gray-500">
        QueryMind · {database} · {new Date().toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })}
      </p>
      {children}
    </div>,
    document.body,
  )
}

// One question and its answer: the summary and the table (or, for other replies, their message).
export function PrintResult({ question, response, heading = 'h2', message = null }) {
  const Heading = heading
  const size = heading === 'h1' ? 'text-xl' : 'text-base'
  const { columns = [], rows = [] } = response ?? {}
  const formats = columns.map((name, i) => columnFormatter(rows.map((row) => row[i]), name, response?.currency))
  return (
    <section className="mt-6 break-inside-avoid-page first:mt-2">
      <Heading className={`${size} font-semibold`}>{question}</Heading>
      {message && <p className="mt-2">{message}</p>}
      {response?.explanation?.summary && <p className="mt-2">{response.explanation.summary}</p>}
      {columns.length > 0 && (
        <table className="mt-4 w-full border-collapse text-xs">
          <thead>
            <tr>
              {columns.map((column) => (
                <th key={column} className="border-b-2 border-gray-400 px-2 py-1 text-left">
                  {columnLabel(column)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, r) => (
              <tr key={r}>
                {row.map((value, i) => (
                  <td key={i} className="border-b border-gray-200 px-2 py-1">
                    {formats[i](value)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {response?.truncated && (
        <p className="mt-3 text-xs text-gray-500">
          The first {rows.length.toLocaleString('en-US')} rows
          {response.total_rows != null ? ` of ${response.total_rows.toLocaleString('en-US')}` : ''}.
        </p>
      )}
    </section>
  )
}
