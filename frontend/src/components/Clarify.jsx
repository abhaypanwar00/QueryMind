import { useState } from 'react'

import Icon from './Icon.jsx'

// A clarifying question in a card: one tile per option (a click answers), or an answer in your words.
// `action` (optional) sits at the end of the question's line, e.g. a close button.
// A question about a glossary term (`clarification.term`) offers to remember the chosen option for
// this database: `onChoose(label, { term })` then asks for it to be saved. Typed answers are not.
export default function Clarify({ clarification, onChoose, action = null }) {
  const [other, setOther] = useState('')
  const [remember, setRemember] = useState(true)
  const term = clarification.term ?? null

  return (
    <div className="max-w-xl space-y-3 rounded-xl border border-line p-4">
      <div className="flex items-start gap-2.5 font-medium">
        <Icon name="help" className="mt-0.5 size-4 shrink-0 text-accent" />
        <p className="min-w-0 flex-1">{clarification.question}</p>
        {action}
      </div>
      <div className="flex flex-col gap-2">
        {clarification.options.map((option) => (
          <button
            key={option.label}
            type="button"
            onClick={() => onChoose(option.label, term && remember ? { term } : null)}
            className="group flex items-start gap-3 rounded-lg border border-line px-3.5 py-2.5 text-left text-sm hover:border-faint hover:bg-sunken"
          >
            <span
              aria-hidden="true"
              className="mt-0.5 size-4 shrink-0 rounded-full border-2 border-line group-hover:border-faint"
            />
            <span>
              <span className="font-medium">{option.label}</span>
              {option.description && <span className="mt-0.5 block text-muted">{option.description}</span>}
            </span>
          </button>
        ))}
      </div>
      {term && (
        <label className="flex items-center gap-2 text-sm text-muted">
          <input
            type="checkbox"
            checked={remember}
            onChange={(event) => setRemember(event.target.checked)}
            className="size-4 accent-[var(--color-accent)]"
          />
          Remember for this database
          <span className="text-faint">(you can forget it later)</span>
        </label>
      )}
      <form
        className="flex items-center gap-2 rounded-xl border border-line bg-surface py-1.5 pr-1.5 pl-3"
        onSubmit={(event) => {
          event.preventDefault()
          if (other.trim()) onChoose(other.trim())
        }}
      >
        <label htmlFor="other-answer" className="sr-only">
          Other answer
        </label>
        <input
          id="other-answer"
          value={other}
          onChange={(event) => setOther(event.target.value)}
          placeholder="Or type your own answer"
          className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-faint"
        />
        <button
          type="submit"
          disabled={!other.trim()}
          aria-label="Answer"
          title="Answer"
          className="grid size-7 shrink-0 place-items-center rounded-full bg-accent text-on-accent hover:bg-accent-hover disabled:bg-line disabled:text-faint"
        >
          <Icon name="arrowUp" className="size-3.5" strokeWidth={2.4} />
        </button>
      </form>
    </div>
  )
}
