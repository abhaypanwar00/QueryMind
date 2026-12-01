import Dialog, { DialogHeader } from './Dialog.jsx'

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

// Every keyboard shortcut, with the keys this computer uses (⌘ on a Mac, Ctrl elsewhere).
export const SHORTCUTS = [
  ['Enter', 'Ask'],
  ['Shift Enter', 'New line'],
  ['/', 'Focus the question box'],
  [isMac ? '⌘K' : 'Ctrl K', 'New chat'],
  [isMac ? '⌘,' : 'Ctrl ,', 'Settings'],
  ['Esc', 'Close a window, menu or search'],
  ['?', 'This list'],
]

export default function ShortcutsDialog({ open, onClose }) {
  return (
    <Dialog open={open} onClose={onClose} label="Keyboard shortcuts" className="max-w-sm">
      <DialogHeader title="Keyboard shortcuts" onClose={onClose} />
      <dl className="divide-y divide-line text-sm">
        {SHORTCUTS.map(([keys, action]) => (
          <div key={action} className="flex items-center justify-between gap-4 py-2">
            <dt className="text-muted">{action}</dt>
            <dd>
              <kbd className="rounded-md border border-line bg-sunken px-1.5 py-0.5 font-sans text-xs">{keys}</kbd>
            </dd>
          </div>
        ))}
      </dl>
    </Dialog>
  )
}
