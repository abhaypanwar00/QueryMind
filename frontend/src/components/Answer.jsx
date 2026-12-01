import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { downloadResult } from '../api.js'
import { copyRich, copyTable, copyText, replyText } from '../clipboard.js'
import { drillQuestions, drillTarget } from '../drill.js'
import { columnFormatter, columnLabel, columnTitle } from '../format.js'
import { highlightSql } from '../sql.js'
import Icon from './Icon.jsx'
import PopMenu, { anchorOf, placeMenu } from './PopMenu.jsx'
import ResultTable from './ResultTable.jsx'
import { Bar, Lines, Loading } from './Shimmer.jsx'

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

// "The Thought Process": a card that opens to three tabs: the steps (a numbered timeline), the
// assumptions (one box, a row each) and the query (coloured, with a copy button).
function Explanation({ explanation, sql }) {
  const [open, setOpen] = useState(false)
  const [copied, setCopied] = useState(false)
  const steps = explanation?.steps ?? []
  const assumptions = explanation?.assumptions ?? []
  const tabs = [
    ...(steps.length ? [['steps', 'Steps']] : []),
    ...(assumptions.length ? [['assumptions', 'Assumptions']] : []),
    ['sql', 'SQL'],
  ]
  const [tab, setTab] = useState(tabs[0][0])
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
    <div className="overflow-hidden rounded-xl border border-line text-sm">
      <button
        type="button"
        onClick={() => setOpen(!open)}
        aria-expanded={open}
        className="flex w-full items-center gap-2.5 px-4 py-2.5 text-left hover:bg-sunken/60"
      >
        <Icon name="route" className="size-4 shrink-0 text-accent" />
        <span className="font-medium">The Thought Process</span>
        <Icon name="chevron" className={`ml-auto size-4 shrink-0 text-faint transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
      {open && (
        <div className="border-t border-line">
          <div role="tablist" aria-label="The Thought Process" className="flex gap-1 border-b border-line px-3">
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
              <ol aria-label="Steps">
                {steps.map((step, i) => (
                  <li key={step} className="relative flex gap-3 pb-3 last:pb-0">
                    {i < steps.length - 1 && (
                      <span aria-hidden="true" className="absolute top-6 bottom-0 left-[11px] w-px bg-line" />
                    )}
                    <span className="z-10 grid size-6 shrink-0 place-items-center rounded-full border border-line bg-surface text-xs font-medium text-muted">
                      {i + 1}
                    </span>
                    <span className="pt-0.5">{step}</span>
                  </li>
                ))}
              </ol>
            )}
            {active === 'assumptions' && (
              <div className="overflow-hidden rounded-lg border border-amber-500/25 bg-amber-500/5">
                <p className="flex items-center gap-2 border-b border-amber-500/20 px-3 py-2 text-xs text-amber-700 dark:text-amber-400">
                  <Icon name="info" className="size-3.5" />
                  Decided for you, since the question didn&apos;t say. Ask again if any of these is wrong.
                </p>
                <ul aria-label="Assumptions" className="divide-y divide-amber-500/15">
                  {assumptions.map((item) => (
                    <li key={item} className="flex gap-2.5 px-3 py-2">
                      <span aria-hidden="true" className="mt-2 size-1.5 shrink-0 rounded-full bg-amber-500" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {active === 'sql' && (
              <section className="overflow-hidden rounded-lg border border-line">
                <div className="flex items-center justify-between border-b border-line bg-sunken px-3 py-1.5">
                  <h4 className="text-xs font-medium text-muted">SQL</h4>
                  <button
                    type="button"
                    onClick={copy}
                    aria-label="Copy the query"
                    title="Copy the query"
                    className="flex items-center gap-1 rounded-md px-1.5 py-0.5 text-xs text-muted hover:bg-surface hover:text-fg"
                  >
                    <Icon name={copied ? 'check' : 'copy'} className="size-3.5" />
                    {copied ? 'Copied' : 'Copy'}
                  </button>
                </div>
                <pre className="overflow-x-auto bg-sunken/50 p-3 font-mono text-xs leading-relaxed">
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
              </section>
            )}
          </div>
        </div>
      )}
    </div>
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
        <div role="menu" aria-label="Download as" className="qm-menu-up absolute bottom-full left-0 z-20 mb-1 w-48 rounded-lg border border-line bg-surface p-1 shadow-lg">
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

const DRILL_WIDTH = 320

// `onAsk(question)` and `onDraft(text)`, when given, let a click on the chart or a table row open
// questions about that part of the result.
export default function Answer({ response, question, database, actions = null, onAsk = null, onDraft = null }) {
  const { explanation, chart, columns, rows } = response
  const [view, setView] = useState(chart && chart.type !== 'metric' ? chart.type : 'table')
  // Answers saved before chart choices existed have no options: offer their own type.
  const chartOptions = (chart?.options ?? [chart?.type]).filter((type) => type in VIEWS && type !== 'table')
  const [note, setNote] = useState(null)
  const [printing, setPrinting] = useState(false)
  const [drill, setDrill] = useState(null) // {target, at}: the questions about a clicked part
  const closeDrill = useCallback(() => setDrill(null), [])
  const metric = chart?.type === 'metric'
  // The result's name: written with the summary, so it arrives with it. Older answers have none, so
  // theirs comes from the columns.
  const fallback = columnTitle(columns, rows) || 'Result'
  const title = explanation ? explanation.title || fallback : response.explanation_pending ? null : fallback
  const heading =
    title === null ? (
      <Bar className="h-4 w-44" />
    ) : (
      <h3 className="qm-fade-in min-w-0 truncate text-sm font-medium" title={title}>
        {title}
      </h3>
    )

  function flash(message) {
    setNote(message)
    setTimeout(() => setNote(null), 2000)
  }

  // Questions about a clicked bar, slice, point or row, in a menu where it was clicked.
  const drillable = Boolean(onAsk) && chart?.type !== 'metric'
  function pick(row, event) {
    const target = drillTarget(columns, row, chart)
    if (!target) return
    setDrill({ target, at: placeMenu(anchorOf(event), DRILL_WIDTH, 4 * 52 + 40, 'left') })
  }
  const tableDrill = drillable ? { name: (row) => drillTarget(columns, row, chart)?.value ?? null, pick } : null

  async function copyReply() {
    try {
      await copyRich(replyText(explanation?.summary ?? '', columns, rows))
      flash('Reply copied')
    } catch {
      flash('Copy failed')
    }
  }

  async function copyTableOnly() {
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
    <div className="qm-fade-in space-y-4">
      {response.verified && <p className="text-xs font-medium text-accent">Verified query</p>}
      {explanation ? (
        <p className="qm-fade-in max-w-prose">{explanation.summary}</p>
      ) : (
        response.explanation_pending && (
          <Loading label="Explaining" className="max-w-prose py-0.5">
            <Lines count={2} />
          </Loading>
        )
      )}
      {!response.checks_passed && (
        <p className="max-w-prose text-sm text-warn">
          Not every check passed, so treat this answer with care: {response.check_notes}
        </p>
      )}

      {metric ? (
        <div className="space-y-1">
          {heading}
          <p className="text-4xl font-semibold tracking-tight tabular-nums">{columnFormatter([rows[0][0]])(rows[0][0])}</p>
        </div>
      ) : (
        <div className="space-y-2">
          <div className="flex items-center gap-1">
            <div className="mr-auto flex min-w-0 items-center">{heading}</div>
            <Action icon="copy" label="Copy table" hint="Copy the table (pastes into spreadsheets and documents)" onClick={copyTableOnly} />
            {chart && <ViewSwitch options={chartOptions} view={view} onChange={setView} />}
          </div>
          {chart && view !== 'table' ? (
            <Suspense fallback={<Bar className="h-72 w-full rounded-lg" />}>
              <ResultChart
                chart={{ ...chart, type: view === 'chart' ? 'bar' : view }}
                columns={columns}
                rows={rows}
                onPick={drillable ? pick : null}
              />
            </Suspense>
          ) : (
            <ResultTable columns={columns} rows={rows} drill={tableDrill} />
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
        <Action icon="copy" label="Copy reply" hint="Copy the reply: the summary and the table" onClick={copyReply} />
        <DownloadMenu truncated={response.truncated} onChoose={download} />
        {actions}
        {note && (
          <span role="status" className="ml-1 text-fg">
            {note}
          </span>
        )}
      </div>

      <Explanation explanation={explanation} sql={response.sql} />
      {drill && (
        <PopMenu
          at={drill.at}
          width={DRILL_WIDTH}
          label={`Ask about ${drill.target.value}`}
          header={`${drill.target.value} · ${drill.target.amount} ${drill.target.measure}`}
          onClose={closeDrill}
          items={[
            ...drillQuestions(drill.target).map((text) => ({ icon: 'chat', label: text, onSelect: () => onAsk(text) })),
            ...(onDraft
              ? [{ icon: 'edit', label: `Ask your own about ${drill.target.value}…`, onSelect: () => onDraft(`About ${drill.target.value}: `) }]
              : []),
          ]}
        />
      )}
      {printing && (
        <PrintView question={question} database={database} response={response} onDone={() => setPrinting(false)} />
      )}
    </div>
  )
}
