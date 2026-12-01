import Dialog from './Dialog.jsx'

// "Are you sure?" before something that cannot be undone (or signs you out): what will happen, then
// Cancel and the action. `danger` colours the action red.
export default function ConfirmDialog({ open, title, action, onConfirm, onCancel, danger = true, children }) {
  return (
    <Dialog open={open} onClose={onCancel} label={title} className="max-w-sm">
      <h2 className="font-medium">{title}</h2>
      <div className="space-y-2 text-sm text-muted">{children}</div>
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} className="rounded-lg border border-line px-3 py-1.5 text-sm hover:border-faint">
          Cancel
        </button>
        <button
          type="button"
          onClick={onConfirm}
          className={`rounded-lg px-4 py-1.5 text-sm font-medium hover:opacity-90 ${
            danger ? 'bg-danger text-white' : 'bg-accent text-on-accent'
          }`}
        >
          {action}
        </button>
      </div>
    </Dialog>
  )
}
