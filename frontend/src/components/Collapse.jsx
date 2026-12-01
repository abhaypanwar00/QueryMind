import { useEffect, useState } from 'react'

const DURATION_MS = 320

// After the browser has drawn the current frame (twice, so the closed state is painted first).
function afterPaint(callback) {
  const frame = window.requestAnimationFrame ?? ((fn) => setTimeout(fn, 16))
  const cancel = window.cancelAnimationFrame ?? clearTimeout
  let inner
  const outer = frame(() => {
    inner = frame(callback)
  })
  return () => {
    cancel(outer)
    if (inner) cancel(inner)
  }
}

// Content that grows open and shrinks closed (height and opacity, both ways). It is added when it
// opens and removed once it has closed; while closing it is hidden from screen readers and the
// keyboard. The height animates through a one-row grid (0fr <-> 1fr), which every current browser
// can transition, unlike height: auto.
export default function Collapse({ open, children, className = '' }) {
  const [rendered, setRendered] = useState(open)
  const [expanded, setExpanded] = useState(open)

  useEffect(() => {
    if (open) {
      setRendered(true)
      return afterPaint(() => setExpanded(true))
    }
    setExpanded(false)
    const timer = setTimeout(() => setRendered(false), DURATION_MS)
    return () => clearTimeout(timer)
  }, [open])

  if (!rendered) return null
  return (
    <div
      data-collapse=""
      data-state={expanded ? 'open' : 'closed'}
      aria-hidden={open ? undefined : 'true'}
      inert={open ? undefined : true}
      className={`grid transition-[grid-template-rows,opacity] duration-[320ms] ease-[cubic-bezier(0.4,0,0.2,1)] motion-reduce:transition-none ${
        expanded ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0'
      } ${className}`}
    >
      {/* The content also slides a few pixels into place as it appears. */}
      <div className="min-h-0 overflow-hidden">
        <div
          className={`transition-transform duration-[320ms] ease-[cubic-bezier(0.4,0,0.2,1)] motion-reduce:transition-none ${
            // No translate once open: a lasting one would capture fixed-position menus inside.
            expanded ? '' : '-translate-y-1.5'
          }`}
        >
          {children}
        </div>
      </div>
    </div>
  )
}
