import { useEffect, useState } from 'react'

// What the status line says for each of the agent's steps (the server's own labels are plain; these
// are for people watching). A step without its own wording shows the server's label.
const WORDING = {
  contextualize: 'Rereading the chat so far…',
  discuss: 'Looking back at the last answer…',
  retrieve: 'Rummaging through the tables…',
  use_verified: 'Found a tried-and-tested query…',
  verified_failed: 'That old query broke; writing a fresh one…',
  triage: 'Working out what you mean…',
  generate: 'Drafting the SQL…',
  static_check: 'Proofreading the query…',
  execute: 'Asking the database nicely…',
  result_check: 'Sanity-checking the numbers…',
  review: 'Double-checking the answer…',
  retry: 'Hmm, fixing a snag…',
  explain: 'Putting it into words…',
  reconnect: 'Reconnecting…',
}

export function wording(step) {
  if (!step) return 'Warming up…'
  if (step.step === 'generate' && step.attempt > 1) return 'Taking another swing at the SQL…'
  return WORDING[step.step] ?? `${step.label.replace(/[.…]+$/, '')}…`
}

// While QueryMind works: one line whose text follows the current step, with a light sweeping across
// it, and a timer counting from when the question started (`since`), so leaving the chat and coming
// back keeps the time. Screen readers hear the plain step name.
export default function Progress({ steps, since = null }) {
  const [shownAt] = useState(() => Date.now())
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])
  const seconds = Math.max(0, Math.floor((now - (since ?? shownAt)) / 1000))

  const current = steps.at(-1)
  return (
    <div className="flex items-center gap-2.5 py-1 text-sm">
      <span aria-hidden="true" className="inline-block size-3.5 shrink-0 animate-spin rounded-full border-2 border-line border-t-accent" />
      {/* Two spans: each class runs its own animation (the text sweep; the fade-in on each change). */}
      <span key={current ? steps.length : 0} aria-hidden="true" className="inline-block qm-fade-in">
        <span data-testid="progress-text" className="qm-shimmer-text">
          {wording(current)}
        </span>
      </span>
      <span aria-hidden="true" className="text-xs text-faint tabular-nums">
        {seconds}s
      </span>
      <span role="status" className="sr-only">
        {current ? current.label : 'Starting'}
      </span>
    </div>
  )
}
