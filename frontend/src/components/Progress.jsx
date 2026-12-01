import { useEffect, useState } from 'react'

import Icon from './Icon.jsx'

const MAX_SHOWN = 6

function Spinner() {
  return <span aria-hidden="true" className="inline-block size-3.5 animate-spin rounded-full border-2 border-line border-t-accent" />
}

// The agent's steps so far in a small card: finished ones ticked, the current one spinning with the
// seconds it has taken.
export default function Progress({ steps }) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [])

  const shown = steps.slice(-MAX_SHOWN)
  return (
    <div className="max-w-md rounded-xl border border-line px-4 py-3 text-sm">
      {shown.length === 0 ? (
        <p className="flex items-center gap-2.5 text-muted">
          <Spinner />
          Starting…
        </p>
      ) : (
        <ol aria-label="Progress" className="space-y-1.5">
          {shown.map((step, i) => {
            const current = i === shown.length - 1
            const label = step.attempt > 1 ? `${step.label} (attempt ${step.attempt})` : step.label
            return (
              <li
                key={`${steps.length - shown.length + i}`}
                aria-current={current ? 'step' : undefined}
                className={`flex items-center gap-2.5 ${current ? 'text-fg' : 'text-muted'}`}
              >
                <span className="grid size-4 place-items-center">
                  {current ? <Spinner /> : <Icon name="check" className="size-3.5 text-accent" strokeWidth={2.4} />}
                </span>
                <span className="flex-1">{label}</span>
                {current && seconds >= 3 && <span className="text-xs tabular-nums text-faint">{seconds}s</span>}
              </li>
            )
          })}
        </ol>
      )}
    </div>
  )
}
