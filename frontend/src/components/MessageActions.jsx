import { useEffect, useState } from 'react'

import { copyText } from '../clipboard.js'
import Collapse from './Collapse.jsx'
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

// How the question was read: the rewritten question and the choices made, behind the quote icon.
// `saved` are the saved choices the answer used ({term, choice}).
function Reading({ understood, choices, saved }) {
  return (
    <section
      aria-label="How I read this"
      className="ml-auto w-full max-w-md space-y-2.5 rounded-xl border border-line bg-surface px-3.5 py-3 text-left text-sm"
    >
      {understood && (
        <div>
          <h3 className="text-xs text-faint">Understood as</h3>
          <p className="mt-0.5">{understood}</p>
        </div>
      )}
      {choices.length > 0 && (
        <div>
          <h3 className="text-xs text-faint">You chose</h3>
          <p className="mt-1 flex flex-wrap gap-1">
            {choices.map((choice) => (
              <span key={choice} className="rounded-md border border-line bg-sunken px-2 py-0.5 text-xs text-muted">
                {choice}
              </span>
            ))}
          </p>
        </div>
      )}
      {saved.length > 0 && (
        <div>
          <h3 className="text-xs text-faint">Your saved choices used</h3>
          <p className="mt-1 flex flex-wrap gap-1">
            {saved.map((c) => (
              <span key={c.term} className="rounded-md border border-line bg-sunken px-2 py-0.5 text-xs text-muted">
                “{c.term}” means {c.choice}
              </span>
            ))}
          </p>
        </div>
      )}
    </section>
  )
}

// Under a question: its versions ("‹ 2/3 ›"), and Copy, Edit, Retry, Branch from here and (when
// there is something to show) How I read this. The buttons show while the pointer is on the
// question (always on touch screens, and while the reading panel is open).
// `readOnly` (a shared chat) keeps only Copy and How I read this.
export default function MessageActions({ turn, understood = null, busy, onEdit, onRetry, onBranch, onSwitchVersion, readOnly = false }) {
  const [copied, setCopied] = useState(false)
  const [reading, setReading] = useState(false)
  const count = turn.versions?.length ?? 1
  const at = turn.versionIndex ?? 0
  const choices = turn.clarifications ?? []
  const saved = turn.response?.saved_choices ?? []
  const canRead = Boolean(understood) || choices.length > 0 || saved.length > 0

  useEffect(() => {
    if (!reading) return
    const close = (event) => event.key === 'Escape' && setReading(false)
    document.addEventListener('keydown', close)
    return () => document.removeEventListener('keydown', close)
  }, [reading])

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
    <div className="flex w-full flex-col items-end">
      <div className="flex items-center gap-0.5 text-xs text-muted">
        <div
          className={`flex items-center gap-0.5 transition-opacity group-hover/question:opacity-100 focus-within:opacity-100 [@media(hover:none)]:opacity-100 ${
            reading ? 'opacity-100' : 'opacity-0'
          }`}
        >
          <Action icon={copied ? 'check' : 'copy'} label={copied ? 'Copied' : 'Copy question'} onClick={copy} />
          {!readOnly && (
            <>
              <Action icon="edit" label="Edit question" onClick={onEdit} disabled={busy} />
              <Action icon="retry" label="Retry question" hint="Ask again (adds a version)" onClick={onRetry} disabled={busy} />
              <Action
                icon="branch"
                label="Branch from here"
                hint="Continue in a new chat from this question; this chat stays as it is"
                onClick={onBranch}
                disabled={busy}
              />
            </>
          )}
          {canRead && (
            <button
              type="button"
              onClick={() => setReading(!reading)}
              aria-expanded={reading}
              aria-label="How I read this"
              title="How I read this: the question as understood, and your choices"
              className={`grid size-7 place-items-center rounded-md hover:bg-sunken hover:text-fg ${reading ? 'bg-sunken text-fg' : ''}`}
            >
              <Icon name="quote" className="size-4" />
            </button>
          )}
        </div>
        {count > 1 && !readOnly && (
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
      <Collapse open={reading && canRead} className="w-full">
        <div className="pt-1.5">
          <Reading understood={understood} choices={choices} saved={saved} />
        </div>
      </Collapse>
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
