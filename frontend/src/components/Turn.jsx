import Answer from './Answer.jsx'
import Clarify from './Clarify.jsx'
import Icon from './Icon.jsx'
import Progress from './Progress.jsx'

// One question and everything QueryMind said about it.
export default function Turn({ turn, onChoose, onRate, onEdit, onAsk, onRetry, busy = false }) {
  const { response } = turn
  return (
    <section aria-live="polite" className="space-y-4">
      <div className="group flex items-start justify-end gap-2">
        <button
          type="button"
          onClick={() => onEdit(turn.question)}
          aria-label="Edit and ask again"
          title="Edit and ask again"
          className="mt-2.5 rounded-md p-1 text-faint opacity-0 group-hover:opacity-100 hover:bg-sunken hover:text-fg focus:opacity-100 [@media(hover:none)]:opacity-100"
        >
          <Icon name="edit" className="size-3.5" />
        </button>
        <div className="max-w-[85%] space-y-1 sm:max-w-[70%]">
          <h2 className="rounded-2xl rounded-tr-md bg-selected px-4 py-2.5 text-[15px] font-normal break-words whitespace-pre-wrap">
            {turn.question}
          </h2>
          {response?.interpreted_question && (
            <p className="px-1 text-right text-xs text-muted">Interpreted as: {response.interpreted_question}</p>
          )}
          {turn.clarifications.length > 0 && (
            <p className="px-1 text-right text-xs text-muted">You chose: {turn.clarifications.join(', ')}</p>
          )}
        </div>
      </div>

      <div className="flex items-start gap-3">
        <span aria-hidden="true" className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-full bg-accent/10 text-accent">
          <Icon name="sparkle" className="size-3.5" />
        </span>
        <div className="min-w-0 flex-1 space-y-4">
          {turn.status === 'loading' && <Progress steps={turn.steps ?? []} />}
          {turn.status === 'error' && (
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <p className="text-danger">{turn.error}</p>
              {onRetry && (
                <button
                  type="button"
                  onClick={onRetry}
                  disabled={busy}
                  className="rounded-lg border border-line px-3 py-1 text-sm hover:border-faint disabled:opacity-40"
                >
                  Retry
                </button>
              )}
            </div>
          )}
          {turn.status === 'clarify' && <Clarify clarification={response.clarification} onChoose={onChoose} />}
          {turn.status === 'declined' && <p className="max-w-prose text-muted">I can't answer this: {response.message}</p>}
          {turn.status === 'explained' && (
            <div className="max-w-prose space-y-3">
              <p>{response.message}</p>
              {response.suggested_question && (
                <button
                  type="button"
                  onClick={() => onAsk(response.suggested_question)}
                  disabled={busy}
                  className="rounded-xl border border-line px-3.5 py-2 text-left text-sm text-accent hover:border-faint hover:bg-sunken disabled:opacity-40"
                >
                  Ask: {response.suggested_question}
                </button>
              )}
            </div>
          )}
          {turn.status === 'answered' && (
            <Answer response={response} question={turn.question} database={turn.database} feedback={turn.feedback} onRate={onRate} />
          )}
        </div>
      </div>
    </section>
  )
}
