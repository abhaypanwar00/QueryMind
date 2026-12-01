import Clarify from './Clarify.jsx'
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
      <Icon name={icon} className="size-4" />
    </button>
  )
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
    <section aria-label="What should change?" className="max-w-xl">
      {state.clarification ? (
        <Clarify clarification={state.clarification} onChoose={onChoose} action={close} />
      ) : (
        <div className="flex items-center gap-2.5 rounded-xl border border-line px-4 py-3 text-sm">
          {state.loading && (
            <span aria-hidden="true" className="inline-block size-3.5 animate-spin rounded-full border-2 border-line border-t-accent" />
          )}
          <p className={`min-w-0 flex-1 ${state.error ? 'text-danger' : 'text-muted'}`}>
            {state.error ?? 'Looking at what might be wrong…'}
          </p>
          {close}
        </div>
      )}
    </section>
  )
}

// Questions to ask next, as chips that ask them.
export function FollowUpChips({ state, onAsk, busy }) {
  if (state.loading) return <p className="text-sm text-muted">Thinking of follow-ups…</p>
  if (state.error) return <p className="text-sm text-danger">{state.error}</p>
  if (!state.questions.length) return <p className="text-sm text-muted">No follow-ups to suggest this time.</p>
  return (
    <div className="flex flex-wrap gap-2" aria-label="Suggested follow-ups" role="group">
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
