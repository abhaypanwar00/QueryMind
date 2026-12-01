import { lazy, Suspense, useState } from 'react'

import { downloadCsv } from '../api.js'
import { copyText } from '../clipboard.js'
import { columnFormatter } from '../format.js'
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
function Action({ icon, label, onClick, active = false }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className={`grid size-7 place-items-center rounded-md hover:bg-sunken hover:text-fg ${active ? 'text-accent' : 'text-muted'}`}
    >
      <Icon name={icon} className="size-4" />
    </button>
  )
}

function Feedback({ state, onRate }) {
  if (state === 'up') return <span className="px-1 text-accent">Saved as a verified query</span>
  if (state === 'down') return <span className="px-1">Thanks, noted</span>
  if (state?.error) return <span className="px-1 text-danger">{state.error}</span>
  return (
    <>
      <Action icon="thumbUp" label="Yes, save as verified" onClick={() => onRate('up')} />
      <Action icon="thumbDown" label="No" onClick={() => onRate('down')} />
    </>
  )
}

export default function Answer({ response, database, feedback, onRate }) {
  const { explanation, chart, columns, rows } = response
  const [view, setView] = useState(chart && chart.type !== 'metric' ? chart.type : 'table')
  // Answers saved before chart choices existed have no options: offer their own type.
  const chartOptions = (chart?.options ?? [chart?.type]).filter((type) => type in VIEWS && type !== 'table')
  const [note, setNote] = useState(null)
  const metric = chart?.type === 'metric'

  function flash(message) {
    setNote(message)
    setTimeout(() => setNote(null), 2000)
  }

  async function copySql() {
    try {
      await copyText(response.sql)
      flash('SQL copied')
    } catch {
      flash('Copy failed')
    }
  }

  async function download() {
    try {
      await downloadCsv({ sql: response.sql, database })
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
        <Action icon="copy" label="Copy SQL" onClick={copySql} />
        <Action
          icon="download"
          label={response.truncated ? 'Download CSV (up to 100,000 rows)' : 'Download CSV'}
          onClick={download}
        />
        {!response.verified && (
          <>
            <span aria-hidden="true" className="mx-1 h-4 w-px bg-line" />
            <Feedback state={feedback} onRate={onRate} />
          </>
        )}
        {note && (
          <span role="status" className="ml-1 text-fg">
            {note}
          </span>
        )}
      </div>

      <Explanation explanation={explanation} sql={response.sql} />
    </div>
  )
}
