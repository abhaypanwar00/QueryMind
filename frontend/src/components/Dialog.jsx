import { useEffect, useRef, useState } from 'react'

// Opens and closes a native <dialog> with `open`, animating both ways (see .qm-dialog in index.css).
// While it closes, `shown` stays true so its content fades out with it. Escape asks the owner to
// close (`onClose`), so it animates too.
export function useModal(open, onClose) {
  const ref = useRef(null)
  const [shown, setShown] = useState(open)
  useEffect(() => {
    const box = ref.current
    if (!box) return undefined
    if (open) {
      box.classList.remove('qm-closing')
      if (!box.open) box.showModal?.()
      setShown(true)
      return undefined
    }
    if (!box.open) {
      setShown(false)
      return undefined
    }
    box.classList.add('qm-closing')
    const finish = () => {
      box.classList.remove('qm-closing')
      box.close?.()
      setShown(false)
    }
    // No closing animation running (reduced motion, or a browser without animations): close now.
    if (!box.getAnimations?.().length) {
      finish()
      return undefined
    }
    const timer = setTimeout(finish, 140)
    return () => clearTimeout(timer)
  }, [open])
  const onCancel = (event) => {
    event.preventDefault()
    onClose()
  }
  return { ref, shown: open || shown, onCancel }
}

// A modal dialog that opens and closes with `open`; Escape or a click outside closes it.
export default function Dialog({ open, onClose, label, children, className = 'max-w-md' }) {
  const { ref, shown, onCancel } = useModal(open, onClose)
  return (
    <dialog
      ref={ref}
      onCancel={onCancel}
      onClose={() => open && onClose()}
      onClick={(event) => event.target === ref.current && onClose()}
      aria-label={label}
      className={`qm-dialog m-auto w-full rounded-xl border border-line bg-surface p-0 text-fg backdrop:bg-black/40 ${className}`}
    >
      {shown && <div className="max-h-[85dvh] space-y-5 overflow-y-auto p-5">{children}</div>}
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
