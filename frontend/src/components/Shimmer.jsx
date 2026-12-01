// Loading placeholders: grey shapes with a soft light sweeping across (see .qm-shimmer in index.css).
// Each is sized like the content it stands for, so nothing jumps when that content fades in.

// One bar; `className` sets its size and shape.
export function Bar({ className = 'h-4 w-full' }) {
  return <span aria-hidden="true" className={`qm-shimmer block rounded-md ${className}`} />
}

// A group of placeholders, announced once to screen readers as `label`.
export function Loading({ label = 'Loading', className = '', children }) {
  return (
    <div role="status" aria-label={label} className={className}>
      {children}
      <span className="sr-only">{label}…</span>
    </div>
  )
}

// Lines of text, the last one shorter.
export function Lines({ count = 2, className = '' }) {
  return (
    <div className={`space-y-2 ${className}`}>
      {Array.from({ length: count }, (_, i) => (
        <Bar key={i} className={`h-3.5 ${i === count - 1 && count > 1 ? 'w-2/3' : 'w-full'}`} />
      ))}
    </div>
  )
}

// List rows like the sidebar's: a title line and, optionally, a smaller detail line.
export function Rows({ count = 3, detail = false }) {
  const widths = ['w-3/4', 'w-1/2', 'w-2/3', 'w-5/6', 'w-3/5', 'w-1/2']
  return (
    <div className="space-y-1">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="space-y-1.5 px-2 py-2">
          <Bar className={`h-3 ${widths[i % widths.length]}`} />
          {detail && <Bar className="h-2.5 w-1/3" />}
        </div>
      ))}
    </div>
  )
}

// A chat while it opens: a question on the right, then a reply with a summary and a result.
export function ChatPlaceholder() {
  return (
    <Loading label="Opening the chat" className="space-y-4">
      <div className="flex justify-end">
        <Bar className="h-10 w-2/5 rounded-2xl" />
      </div>
      <Lines count={2} className="max-w-xl" />
      <Bar className="h-56 w-full rounded-lg" />
    </Loading>
  )
}
