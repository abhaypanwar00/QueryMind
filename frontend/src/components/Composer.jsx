import { useEffect } from 'react'

import Icon from './Icon.jsx'

export const MAX_QUESTION = 2000
const SHOW_COUNT_FROM = 1800

// The question box. Enter asks; Shift+Enter adds a new line. It grows with its text. While an
// answer is on its way (`onStop`), the send button becomes Stop.
export default function Composer({ draft, onDraft, onAsk, onStop = null, disabled, inputRef }) {
  useEffect(() => {
    const box = inputRef.current
    if (!box) return
    box.style.height = 'auto'
    // An empty box keeps its one-line height: browsers measure the placeholder too, which can
    // wrap into many lines while the page is still laying out.
    if (draft) box.style.height = `${Math.min(box.scrollHeight, 200)}px`
  }, [draft, inputRef])

  function submit(event) {
    event.preventDefault()
    const question = draft.trim()
    if (!question || disabled) return
    onAsk(question)
  }

  return (
    <form onSubmit={submit}>
      <div className="flex items-end gap-2 rounded-2xl border border-line bg-surface p-2 shadow-sm">
        <label htmlFor="question" className="sr-only">
          Question
        </label>
        <textarea
          id="question"
          ref={inputRef}
          rows={1}
          value={draft}
          onChange={(event) => onDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.shiftKey) submit(event)
          }}
          maxLength={MAX_QUESTION}
          placeholder="Ask a question about your data"
          className="max-h-[200px] flex-1 resize-none bg-transparent px-2 py-1.5 outline-none placeholder:text-faint"
        />
        {draft.length >= SHOW_COUNT_FROM && (
          <span className="self-center text-xs tabular-nums text-muted">
            {draft.length.toLocaleString('en-US')} / {MAX_QUESTION.toLocaleString('en-US')}
          </span>
        )}
        {onStop ? (
          <button
            type="button"
            onClick={onStop}
            aria-label="Stop"
            title="Stop answering"
            className="grid size-8 shrink-0 place-items-center rounded-lg text-fg hover:bg-sunken"
          >
            <span aria-hidden="true" className="block size-2.5 rounded-[2px] bg-current" />
          </button>
        ) : (
          <button
            type="submit"
            disabled={disabled || !draft.trim()}
            aria-label="Ask"
            title="Ask (Enter)"
            className="grid size-8 shrink-0 place-items-center rounded-lg text-fg hover:bg-sunken disabled:cursor-not-allowed disabled:text-faint disabled:hover:bg-transparent"
          >
            <Icon name="enter" className="size-[18px]" strokeWidth={2} />
          </button>
        )}
      </div>
      <p className="mt-1.5 hidden text-center text-xs text-faint sm:block">
        Enter to ask · Shift+Enter for a new line · / to focus
      </p>
    </form>
  )
}
