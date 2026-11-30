import { useEffect, useRef } from 'react'

// A modal dialog that opens and closes with `open`; Escape or a click outside closes it.
export default function Dialog({ open, onClose, label, children, className = 'max-w-md' }) {
  const dialog = useRef(null)
  useEffect(() => {
    const box = dialog.current
    if (!box) return
    if (open && !box.open) box.showModal?.()
    if (!open && box.open) box.close?.()
  }, [open])
  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && onClose()}
      aria-label={label}
      className={`m-auto w-full rounded-xl border border-line bg-surface p-0 text-fg backdrop:bg-black/40 ${className}`}
    >
      {open && <div className="max-h-[85dvh] space-y-5 overflow-y-auto p-5">{children}</div>}
    </dialog>
  )
}

export function DialogHeader({ title, onClose, action = 'Done' }) {
  return (
    <div className="flex items-center justify-between">
      <h2 className="font-medium">{title}</h2>
      <button type="button" onClick={onClose} className="text-sm text-muted hover:text-fg">
        {action}
      </button>
    </div>
  )
}
