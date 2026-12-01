import { useEffect, useRef } from 'react'

import Clarify from './Clarify.jsx'
import Icon from './Icon.jsx'
import { Bar, Loading } from './Shimmer.jsx'
import { describeError } from '../errors.js'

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
      <Icon name={icon} className="size-4" />
    </button>
  )
}

// Keeps a card that opens under the reply in view as it appears and as its content arrives.
function useShown(state) {
  const ref = useRef(null)
  useEffect(() => {
    ref.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' })
  }, [state])
  return ref
}

// The reply's own actions, after Copy and Download: branch, retry (asks what to change), follow-ups.
export function ReplyButtons({ busy, onBranch, onRetry, onFollowUps }) {
  return (
    <>
      <Action
        icon="branch"
        label="Branch from here"
        hint="Continue in a new chat from this answer; this chat stays as it is"
        onClick={onBranch}
        disabled={busy}
      />
      <Action icon="retry" label="Retry" hint="Not right? I'll ask what to change, then try again" onClick={onRetry} disabled={busy} />
      <Action icon="bulb" label="Suggest follow-ups" hint="Ideas for what to ask next" onClick={onFollowUps} disabled={busy} />
    </>
  )
}

// After Retry: the question about what to change, with its choices (or your own words).
export function ChangeCard({ state, onChoose, onClose }) {
  const ref = useShown(state)
  const close = (
    <button
      type="button"
      onClick={onClose}
      aria-label="Close"
      className="-mt-0.5 -mr-1 shrink-0 rounded-md p-1 text-faint hover:bg-sunken hover:text-fg"
    >
      <Icon name="close" className="size-4" />
    </button>
  )
  return (
    <section ref={ref} aria-label="What should change?" className="max-w-xl scroll-mb-24">
      {state.clarification ? (
        <div className="qm-fade-in">
          <Clarify clarification={state.clarification} onChoose={onChoose} action={close} />
        </div>
      ) : state.loading ? (
        // Shaped like the question card that replaces it: a question line and two choices.
        <Loading label="Looking at what might be wrong" className="space-y-3 rounded-xl border border-line p-4">
          <div className="flex items-center gap-2.5">
            <Bar className="h-4 w-3/5" />
            <span className="ml-auto">{close}</span>
          </div>
          <Bar className="h-14 w-full rounded-lg" />
          <Bar className="h-14 w-full rounded-lg" />
        </Loading>
      ) : (
        <div className="flex items-center gap-2.5 rounded-xl border border-line px-4 py-3 text-sm">
          <p className="min-w-0 flex-1 text-danger">{state.error}</p>
          {close}
        </div>
      )}
    </section>
  )
}

// Questions to ask next, as chips that ask them.
export function FollowUpChips({ state, onAsk, busy }) {
  const ref = useShown(state)
  if (state.loading) {
    return (
      <p ref={ref} role="status" className="scroll-mb-24 py-1.5 text-sm">
        <span className="qm-shimmer-text">Thinking of follow-ups…</span>
      </p>
    )
  }
  if (state.error) {
    const { title, detail } = describeError(state.error)
    return (
      <p ref={ref} role="alert" className="qm-fade-in flex scroll-mb-24 items-start gap-2 text-sm text-muted">
        <Icon name="info" className="mt-0.5 size-4 shrink-0 text-danger" />
        <span>
          <span className="font-medium text-fg">{title}.</span> {detail}
        </span>
      </p>
    )
  }
  if (!state.questions.length) {
    return (
      <p ref={ref} className="scroll-mb-24 text-sm text-muted">
        No follow-ups to suggest this time.
      </p>
    )
  }
  return (
    <div ref={ref} className="qm-fade-in flex scroll-mb-24 flex-wrap gap-2" aria-label="Suggested follow-ups" role="group">
      {state.questions.map((question) => (
        <button
          key={question}
          type="button"
          onClick={() => onAsk(question)}
          disabled={busy}
          aria-label={`Ask: ${question}`}
          className="rounded-full border border-line px-3 py-1.5 text-left text-sm text-muted hover:border-accent hover:text-fg disabled:opacity-40"
        >
          {question}
        </button>
      ))}
    </div>
  )
}
