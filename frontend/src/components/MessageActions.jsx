import { useState } from 'react'

import { copyText } from '../clipboard.js'
import Icon from './Icon.jsx'

function Action({ icon, label, hint, onClick, disabled }) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={hint ?? label}
      className="grid size-7 place-items-center rounded-md text-muted hover:bg-sunken hover:text-fg disabled:opacity-40 disabled:hover:bg-transparent"
    >
      <Icon name={icon} className="size-3.5" />
    </button>
  )
}

// Under a question: its versions ("‹ 2/3 ›"), and Copy, Edit, Retry and Branch from here. The
// buttons show while the pointer is on the question (always on touch screens).
export default function MessageActions({ turn, busy, onEdit, onRetry, onBranch, onSwitchVersion }) {
  const [copied, setCopied] = useState(false)
  const count = turn.versions?.length ?? 1
  const at = turn.versionIndex ?? 0

  async function copy() {
    try {
      await copyText(turn.question)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }

  return (
    <div className="flex items-center gap-0.5 text-xs text-muted">
      <div className="flex items-center gap-0.5 opacity-0 transition-opacity group-hover/question:opacity-100 focus-within:opacity-100 [@media(hover:none)]:opacity-100">
        <Action icon={copied ? 'check' : 'copy'} label={copied ? 'Copied' : 'Copy question'} onClick={copy} />
        <Action icon="edit" label="Edit question" onClick={onEdit} disabled={busy} />
        <Action icon="retry" label="Retry question" hint="Ask again (adds a version)" onClick={onRetry} disabled={busy} />
        <Action
          icon="branch"
          label="Branch from here"
          hint="Continue in a new chat from this question; this chat stays as it is"
          onClick={onBranch}
          disabled={busy}
        />
      </div>
      {count > 1 && (
        <div className="ml-1 flex items-center" aria-label={`Version ${at + 1} of ${count}`} role="group">
          <Action icon="chevronLeft" label="Previous version" onClick={() => onSwitchVersion(at - 1)} disabled={busy || at === 0} />
          <span className="min-w-8 text-center tabular-nums">
            {at + 1}/{count}
          </span>
          <Action
            icon="chevronRight"
            label="Next version"
            onClick={() => onSwitchVersion(at + 1)}
            disabled={busy || at === count - 1}
          />
        </div>
      )}
    </div>
  )
}

// The question's bubble while it is being edited: Enter (or Send) asks it, Escape (or Cancel) stops.
export function EditBox({ question, onSend, onCancel }) {
  const [text, setText] = useState(question)
  const send = () => text.trim() && onSend(text.trim())
  return (
    <div className="w-full max-w-[85%] rounded-2xl border border-line bg-surface p-2 sm:max-w-[70%]">
      <label htmlFor="edit-question" className="sr-only">
        Edited question
      </label>
      <textarea
        id="edit-question"
        autoFocus
        rows={Math.min(6, Math.max(2, Math.ceil(text.length / 60)))}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onFocus={(event) => event.target.setSelectionRange(event.target.value.length, event.target.value.length)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey) {
            event.preventDefault()
            send()
          } else if (event.key === 'Escape') {
            event.stopPropagation()
            onCancel()
          }
        }}
        maxLength={2000}
        className="w-full resize-none bg-transparent px-2 py-1 text-[15px] outline-none"
      />
      <div className="flex justify-end gap-2">
        <button type="button" onClick={onCancel} className="rounded-lg border border-line px-3 py-1 text-sm hover:border-faint">
          Cancel
        </button>
        <button
          type="button"
          onClick={send}
          disabled={!text.trim()}
          className="rounded-lg bg-accent px-3 py-1 text-sm font-medium text-on-accent hover:bg-accent-hover disabled:bg-line disabled:text-faint"
        >
          Send
        </button>
      </div>
    </div>
  )
}
