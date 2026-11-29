import { lazy, Suspense } from 'react'

import { formatValue } from '../format.js'
import ResultTable from './ResultTable.jsx'

// The charting library is most of the bundle, so it loads only when an answer has a chart.
const ResultChart = lazy(() => import('./ResultChart.jsx'))

function Feedback({ state, onRate }) {
  if (state === 'up') return <p className="text-xs text-neutral-500">Saved as a verified query.</p>
  if (state === 'down') return <p className="text-xs text-neutral-500">Thanks, noted.</p>
  if (state?.error) return <p className="text-xs text-red-600">{state.error}</p>
  return (
    <div className="flex items-center gap-1 text-xs text-neutral-500">
      <span className="mr-1">Was this right?</span>
      <button
        type="button"
        aria-label="Yes, save as verified"
        onClick={() => onRate('up')}
        className="rounded px-1.5 py-0.5 hover:bg-neutral-100"
      >
        👍
      </button>
      <button
        type="button"
        aria-label="No"
        onClick={() => onRate('down')}
        className="rounded px-1.5 py-0.5 hover:bg-neutral-100"
      >
        👎
      </button>
    </div>
  )
}

export default function Answer({ response, feedback, onRate }) {
  const { explanation, chart, columns, rows } = response
  const metric = chart?.type === 'metric'

  return (
    <div className="space-y-4">
      {response.verified && (
        <p className="text-xs font-medium text-blue-600">Verified query</p>
      )}
      {explanation && <p className="text-sm">{explanation.summary}</p>}
      {!response.checks_passed && (
        <p className="text-xs text-amber-700">
          Not every check passed, so treat this answer with care: {response.check_notes}
        </p>
      )}

      {metric ? (
        <p className="text-3xl font-semibold tabular-nums">{formatValue(rows[0][0])}</p>
      ) : (
        <>
          {chart && (
            <Suspense fallback={<div className="h-56" />}>
              <ResultChart chart={chart} columns={columns} rows={rows} />
            </Suspense>
          )}
          <ResultTable columns={columns} rows={rows} truncated={response.truncated} />
        </>
      )}

      {response.warnings.map((warning) => (
        <p key={warning} className="text-xs text-amber-700">
          {warning}
        </p>
      ))}

      <details className="text-sm">
        <summary className="cursor-pointer text-neutral-500 hover:text-neutral-900">
          How this was answered
        </summary>
        <div className="mt-2 space-y-3">
          {explanation?.steps.length > 0 && (
            <ol className="list-decimal space-y-1 pl-5">
              {explanation.steps.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
          )}
          {explanation?.assumptions.length > 0 && (
            <div>
              <p className="text-neutral-500">Assumptions</p>
              <ul className="list-disc space-y-1 pl-5">
                {explanation.assumptions.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            </div>
          )}
          <pre className="overflow-x-auto rounded-lg bg-neutral-50 p-3 font-mono text-xs">
            {response.sql}
          </pre>
        </div>
      </details>

      {!response.verified && <Feedback state={feedback} onRate={onRate} />}
    </div>
  )
}
