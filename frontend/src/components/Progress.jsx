import { useEffect, useState } from 'react'

const MAX_SHOWN = 6

// The agent's steps so far: finished ones ticked, the current one pulsing, with elapsed seconds.
export default function Progress({ steps }) {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [])

  const shown = steps.slice(-MAX_SHOWN)
  if (shown.length === 0) return <p className="text-sm text-muted">Starting…</p>
  return (
    <ol aria-label="Progress" className="space-y-1 text-sm">
      {shown.map((step, i) => {
        const current = i === shown.length - 1
        const label = step.attempt > 1 ? `${step.label} (attempt ${step.attempt})` : step.label
        return (
          <li key={`${steps.length - shown.length + i}`} className={current ? 'text-fg' : 'text-faint'}>
            <span aria-hidden="true" className="mr-2 inline-block w-3 text-center">
              {current ? <span className="inline-block size-1.5 animate-pulse rounded-full bg-accent" /> : '✓'}
            </span>
            {label}
            {current && seconds >= 3 && <span className="ml-2 text-faint">{seconds}s</span>}
          </li>
        )
      })}
    </ol>
  )
}
