import { useState } from 'react'

import Icon from './Icon.jsx'

// The answer receipt: what the query read, kept, left out and added up. The server works every
// line out from the query itself and small counts, so unlike the steps it is not model-written.

const LABELS = {
  tables: 'Read',
  saved: 'Your choice',
  join: 'Joined',
  unmatched: 'Left out',
  filter: 'Kept',
  empty: 'Left out',
  group: 'Grouped',
  measure: 'Added up',
  rows: 'Rows',
  order: 'Order',
  note: 'Note',
}

// Where a filter came from, in the user's terms.
const SOURCES = {
  choice: ['Your choice', 'You picked this when asked what you meant'],
  question: ['Your words', 'Your question says this'],
  saved: ['Saved choice', 'From the meaning you saved for a term in this database'],
  definition: ['Definition', 'From a business definition your question uses'],
  date: ['Date resolved', 'An exact range for a relative period such as "last quarter"'],
  assumed: ['Assumed', 'Your question did not say this; the query decided it'],
}

const STATUS = {
  ok: ['check', 'text-muted', 'Checked: no rows counted twice'],
  warn: ['info', 'text-warn', 'This join repeats rows, so totals count some rows more than once'],
  unknown: ['info', 'text-faint', 'Not checked for repeated rows'],
}

// On phones the tag sits under the text (`className` says where); from `sm` up, at the right.
function Source({ source, className }) {
  const [label, hint] = SOURCES[source]
  const assumed = source === 'assumed'
  return (
    <span
      title={hint}
      className={`${className} w-fit shrink-0 rounded-full border px-2 py-px text-xs whitespace-nowrap ${
        assumed ? 'border-amber-500/30 bg-amber-500/5 text-warn' : 'border-line text-muted'
      }`}
    >
      {label}
    </span>
  )
}

// A saved choice the answer used, with Forget (`onForget` returns a promise; none in shared chats).
function SavedLine({ line, onForget }) {
  const [state, setState] = useState('saved') // saved | forgetting | forgotten | failed
  async function forget() {
    setState('forgetting')
    try {
      await onForget(line.choice_id)
      setState('forgotten')
    } catch {
      setState('failed')
    }
  }
  return (
    <li className="flex items-start gap-3 px-3 py-2">
      <span className="w-16 shrink-0 pt-px text-xs text-faint sm:w-20">{LABELS.saved}</span>
      <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
        <span className={state === 'forgotten' ? 'text-muted line-through' : ''}>{line.text}</span>
        <span className="block text-xs text-muted">
          {state === 'forgotten'
            ? 'Forgotten: you will be asked what it means next time.'
            : state === 'failed'
              ? 'Could not forget it just now. Try again, or use Settings → Saved choices.'
              : line.detail}
        </span>
      </span>
      {onForget && line.choice_id != null && state !== 'forgotten' && (
        <button
          type="button"
          onClick={forget}
          disabled={state === 'forgetting'}
          className="shrink-0 rounded-md px-1.5 py-0.5 text-xs text-accent hover:bg-sunken disabled:opacity-40"
        >
          Forget
        </button>
      )}
    </li>
  )
}

function Line({ line }) {
  const leftOut = line.kind === 'unmatched' || line.kind === 'empty'
  const status = line.status ? STATUS[line.status] : null
  const label = line.kind === 'measure' && line.detail?.startsWith('counts') ? 'Counted' : LABELS[line.kind]
  return (
    <li className="flex items-start gap-3 px-3 py-2">
      <span className="w-16 shrink-0 pt-px text-xs text-faint sm:w-20">{label}</span>
      <span className={`min-w-0 flex-1 [overflow-wrap:anywhere] ${leftOut ? 'text-warn' : ''}`}>
        <span className={line.kind === 'measure' || line.kind === 'join' ? 'font-mono text-xs' : ''}>
          {line.text}
        </span>
        {line.detail && <span className="block text-xs text-muted">{line.detail}</span>}
        {line.source && <Source source={line.source} className="mt-1 block sm:hidden" />}
      </span>
      {status && (
        <span title={status[2]} className={`shrink-0 pt-0.5 ${status[1]}`}>
          <Icon name={status[0]} className="size-3.5" />
          <span className="sr-only">{status[2]}</span>
        </span>
      )}
      {line.source && <Source source={line.source} className="hidden sm:inline" />}
    </li>
  )
}

export default function Receipt({ receipt, onForgetChoice = null }) {
  return (
    <div className="space-y-2">
      <p className="text-xs text-muted">Worked out from the query and the data, not written by the model.</p>
      <ul aria-label="Receipt" className="divide-y divide-line overflow-hidden rounded-lg border border-line">
        {receipt.lines.map((line, i) =>
          line.kind === 'saved' ? (
            <SavedLine key={`${line.kind}-${i}`} line={line} onForget={onForgetChoice} />
          ) : (
            <Line key={`${line.kind}-${i}`} line={line} />
          ),
        )}
      </ul>
      {!receipt.complete && (
        <p className="text-xs text-faint">Some parts of this query could not be checked or counted in time.</p>
      )}
    </div>
  )
}
