import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { downloadResult } from '../api.js'
import { copyTable, copyText } from '../clipboard.js'
import { columnFormatter, columnLabel } from '../format.js'
import { highlightSql } from '../sql.js'
import Icon from './Icon.jsx'
import ResultTable from './ResultTable.jsx'

// The charting library is most of the bundle, so it loads only when an answer has a chart.
const ResultChart = lazy(() => import('./ResultChart.jsx'))

const VIEWS = {
  bar: ['chart', 'Bar chart'],
  line: ['line', 'Line chart'],
  pie: ['pie', 'Pie chart'],
  table: ['table', 'Table'],
}

// The chart types that fit this result, then the table.
function ViewSwitch({ options, view, onChange }) {
  return (
    <div role="radiogroup" aria-label="Show as" className="flex rounded-lg border border-line p-0.5">
      {[...options, 'table'].map((value) => [value, ...VIEWS[value]]).map(([value, icon, label]) => (
        <button
          key={value}
          type="button"
          role="radio"
          aria-checked={view === value}
          aria-label={label}
          title={label}
          onClick={() => onChange(value)}
          className={`rounded-md p-1.5 ${view === value ? 'bg-sunken text-fg' : 'text-muted hover:text-fg'}`}
        >
          <Icon name={icon} />
        </button>
      ))}
    </div>
  )
}

const SQL_COLOURS = {
  keyword: 'text-accent',
  function: 'text-violet-600 dark:text-violet-400',
  string: 'text-emerald-700 dark:text-emerald-400',
  number: 'text-amber-700 dark:text-amber-400',
  identifier: 'text-sky-700 dark:text-sky-300',
  comment: 'italic text-faint',
}

// "How this was answered": the steps, the assumptions and the SQL (coloured, with a copy button).
function Explanation({ explanation, sql }) {
  const tabs = [
    ...(explanation?.steps.length ? [['steps', 'Steps']] : []),
    ...(explanation?.assumptions.length ? [['assumptions', 'Assumptions']] : []),
    ['sql', 'SQL'],
  ]
  const [tab, setTab] = useState(tabs[0][0])
  const [copied, setCopied] = useState(false)
  const active = tabs.some(([id]) => id === tab) ? tab : tabs[0][0]

  async function copy() {
    try {
      await copyText(sql)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }

  return (
    <details className="text-sm">
      <summary className="w-fit cursor-pointer text-muted hover:text-fg">How this was answered</summary>
      <div className="mt-3 max-w-3xl overflow-hidden rounded-xl border border-line">
        <div role="tablist" aria-label="How this was answered" className="flex gap-1 border-b border-line px-2">
          {tabs.map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={active === id}
              onClick={() => setTab(id)}
              className={`-mb-px border-b-2 px-3 py-2 text-sm ${
                active === id ? 'border-accent text-fg' : 'border-transparent text-muted hover:text-fg'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <div role="tabpanel" className="p-4">
          {active === 'steps' && (
            <ol className="list-decimal space-y-1.5 pl-5">
              {explanation.steps.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
          )}
          {active === 'assumptions' && (
            <ul className="list-disc space-y-1.5 pl-5">
              {explanation.assumptions.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          )}
          {active === 'sql' && (
            <div className="relative">
              <button
                type="button"
                onClick={copy}
                aria-label="Copy the query"
                title="Copy the query"
                className="absolute top-2 right-2 flex items-center gap-1 rounded-md border border-line bg-surface px-2 py-1 text-xs text-muted hover:text-fg"
              >
                <Icon name={copied ? 'check' : 'copy'} className="size-3.5" />
                {copied ? 'Copied' : 'Copy'}
              </button>
              <pre className="overflow-x-auto rounded-lg bg-sunken p-3 pr-20 font-mono text-xs leading-relaxed">
                {highlightSql(sql ?? '').map((token, i) =>
                  token.kind === 'plain' ? (
                    token.text
                  ) : (
                    <span key={i} className={SQL_COLOURS[token.kind]}>
                      {token.text}
                    </span>
                  ),
                )}
              </pre>
            </div>
          )}
        </div>
      </div>
    </details>
  )
}

// A small icon button with a tooltip; `label` is also its name for screen readers.
function Action({ icon, label, hint, onClick, active = false, ...rest }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={hint ?? label}
      {...rest}
      className={`grid size-7 place-items-center rounded-md hover:bg-sunken hover:text-fg ${active ? 'text-accent' : 'text-muted'}`}
    >
      <Icon name={icon} className="size-4" />
    </button>
  )
}

// One button: keep this question and its SQL as a verified query, reused for similar questions.
function SaveVerified({ state, onRate }) {
  if (state === 'up') {
    return (
      <span className="flex items-center gap-1 px-1 text-accent">
        <Icon name="bookmark" filled className="size-3.5" />
        Saved as a verified query
      </span>
    )
  }
  if (state?.error) return <span className="px-1 text-danger">{state.error}</span>
  return (
    <Action
      icon="bookmark"
      label="Save as verified query"
      hint="Save as a verified query: reuse this SQL when anyone asks something similar about this database"
      onClick={() => onRate('up')}
    />
  )
}

const FORMATS = [
  ['csv', 'CSV'],
  ['xlsx', 'Excel (.xlsx)'],
  ['json', 'JSON'],
  ['sqlite', 'SQLite database'],
  ['pdf', 'PDF (print)'],
]

// The download icon and its menu of file formats.
function DownloadMenu({ truncated, onChoose }) {
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  useEffect(() => {
    if (!open) return
    box.current?.querySelector('[role="menuitem"]')?.focus()
    const outside = (event) => box.current && !box.current.contains(event.target) && setOpen(false)
    document.addEventListener('mousedown', outside)
    return () => document.removeEventListener('mousedown', outside)
  }, [open])
  return (
    <div
      ref={box}
      className="relative"
      onKeyDown={(event) => {
        if (event.key === 'Escape') setOpen(false)
      }}
    >
      <Action
        icon="download"
        label="Download"
        hint={truncated ? 'Download the full result (up to 100,000 rows)' : 'Download'}
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      />
      {open && (
        <div role="menu" aria-label="Download as" className="absolute bottom-full left-0 z-20 mb-1 w-48 rounded-lg border border-line bg-surface p-1 shadow-lg">
          <p className="px-2.5 pt-1 pb-1.5 text-[11px] text-faint">{truncated ? 'Full result as' : 'Download as'}</p>
          {FORMATS.map(([format, label]) => (
            <button
              key={format}
              type="button"
              role="menuitem"
              onClick={() => {
                setOpen(false)
                onChoose(format)
              }}
              className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left text-sm text-fg hover:bg-selected focus:outline-none focus-visible:bg-selected"
            >
              <Icon name={format === 'pdf' ? 'printer' : 'download'} className="size-3.5 text-muted" />
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

// What "PDF (print)" prints: the question, the summary and the table, on a plain white page.
function PrintView({ question, database, response, onDone }) {
  useEffect(() => {
    document.body.classList.add('qm-printing')
    const done = () => onDone()
    window.addEventListener('afterprint', done)
    const timer = setTimeout(() => window.print?.(), 50)
    return () => {
      clearTimeout(timer)
      window.removeEventListener('afterprint', done)
      document.body.classList.remove('qm-printing')
    }
  }, [onDone])
  const { columns, rows } = response
  const formats = columns.map((_, i) => columnFormatter(rows.map((row) => row[i])))
  return createPortal(
    <div className="qm-print bg-white p-8 text-sm text-black">
      <p className="text-xs text-gray-500">
        QueryMind · {database} · {new Date().toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })}
      </p>
      <h1 className="mt-2 text-xl font-semibold">{question}</h1>
      {response.explanation?.summary && <p className="mt-2">{response.explanation.summary}</p>}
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
      {response.truncated && (
        <p className="mt-3 text-xs text-gray-500">
          The first {response.row_count.toLocaleString('en-US')} rows
          {response.total_rows != null ? ` of ${response.total_rows.toLocaleString('en-US')}` : ''}. Download Excel or
          CSV for all of them.
        </p>
      )}
    </div>,
    document.body,
  )
}

export default function Answer({ response, question, database, feedback, onRate }) {
  const { explanation, chart, columns, rows } = response
  const [view, setView] = useState(chart && chart.type !== 'metric' ? chart.type : 'table')
  // Answers saved before chart choices existed have no options: offer their own type.
  const chartOptions = (chart?.options ?? [chart?.type]).filter((type) => type in VIEWS && type !== 'table')
  const [note, setNote] = useState(null)
  const [printing, setPrinting] = useState(false)
  const metric = chart?.type === 'metric'

  function flash(message) {
    setNote(message)
    setTimeout(() => setNote(null), 2000)
  }

  async function copy() {
    try {
      await copyTable(columns, rows)
      flash(`Table copied (${rows.length.toLocaleString('en-US')} ${rows.length === 1 ? 'row' : 'rows'})`)
    } catch {
      flash('Copy failed')
    }
  }

  async function download(format) {
    if (format === 'pdf') return setPrinting(true)
    try {
      await downloadResult({ sql: response.sql, database, format, title: question })
    } catch (error) {
      flash(error.message)
    }
  }

  return (
    <div className="space-y-4">
      {response.verified && <p className="text-xs font-medium text-accent">Verified query</p>}
      {explanation ? (
        <p className="max-w-prose">{explanation.summary}</p>
      ) : (
        response.explanation_pending && <p className="text-sm text-muted">Explaining…</p>
      )}
      {!response.checks_passed && (
        <p className="max-w-prose text-sm text-warn">
          Not every check passed, so treat this answer with care: {response.check_notes}
        </p>
      )}

      {metric ? (
        <p className="text-4xl font-semibold tracking-tight tabular-nums">{columnFormatter([rows[0][0]])(rows[0][0])}</p>
      ) : (
        <div className="space-y-2">
          {chart && (
            <div className="flex justify-end">
              <ViewSwitch options={chartOptions} view={view} onChange={setView} />
            </div>
          )}
          {chart && view !== 'table' ? (
            <Suspense fallback={<div className="h-72" />}>
              <ResultChart chart={{ ...chart, type: view === 'chart' ? 'bar' : view }} columns={columns} rows={rows} />
            </Suspense>
          ) : (
            <ResultTable columns={columns} rows={rows} />
          )}
        </div>
      )}

      {response.warnings.map((warning) => (
        <p key={warning} className="max-w-prose text-sm text-warn">
          {warning}
        </p>
      ))}

      <div className="flex flex-wrap items-center gap-1 text-xs text-muted">
        <span className="mr-2">
          {response.truncated && response.total_rows != null
            ? `First ${response.row_count.toLocaleString('en-US')} of ${response.total_rows.toLocaleString('en-US')} rows`
            : `${response.row_count} ${response.row_count === 1 ? 'row' : 'rows'}${response.truncated ? ' shown' : ''}`}
        </span>
        <Action icon="copy" label="Copy table" hint="Copy the table (pastes into spreadsheets and documents)" onClick={copy} />
        <DownloadMenu truncated={response.truncated} onChoose={download} />
        {!response.verified && (
          <>
            <span aria-hidden="true" className="mx-1 h-4 w-px bg-line" />
            <SaveVerified state={feedback} onRate={onRate} />
          </>
        )}
        {note && (
          <span role="status" className="ml-1 text-fg">
            {note}
          </span>
        )}
      </div>

      <Explanation explanation={explanation} sql={response.sql} />
      {printing && (
        <PrintView question={question} database={database} response={response} onDone={() => setPrinting(false)} />
      )}
    </div>
  )
}
