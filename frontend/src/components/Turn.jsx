import Answer from './Answer.jsx'
import Clarify from './Clarify.jsx'
import Icon from './Icon.jsx'
import Progress from './Progress.jsx'

// One question and everything QueryMind said about it.
export default function Turn({ turn, onChoose, onRate, onEdit, onAsk, onRetry, busy = false }) {
  const { response } = turn
  return (
    <section aria-live="polite" className="space-y-4">
      <div className="group flex items-start gap-2">
        <h2 className="max-w-prose text-lg font-medium">{turn.question}</h2>
        <button
          type="button"
          onClick={() => onEdit(turn.question)}
          aria-label="Edit and ask again"
          title="Edit and ask again"
          className="mt-1 text-faint opacity-0 group-hover:opacity-100 hover:text-fg focus:opacity-100"
        >
          <Icon name="edit" />
        </button>
      </div>
      {response?.interpreted_question && (
        <p className="max-w-prose text-sm text-muted">Interpreted as: {response.interpreted_question}</p>
      )}
      {turn.clarifications.length > 0 && (
        <p className="text-xs text-muted">You chose: {turn.clarifications.join(', ')}</p>
      )}
      {turn.status === 'loading' && <Progress steps={turn.steps ?? []} />}
      {turn.status === 'error' && (
        <div className="flex flex-wrap items-center gap-3 text-sm">
          <p className="text-danger">{turn.error}</p>
          {onRetry && (
            <button type="button" onClick={onRetry} disabled={busy} className="text-accent hover:underline disabled:opacity-40">
              Retry
            </button>
          )}
        </div>
      )}
      {turn.status === 'clarify' && <Clarify clarification={response.clarification} onChoose={onChoose} />}
      {turn.status === 'declined' && (
        <p className="max-w-prose text-muted">I can't answer this: {response.message}</p>
      )}
      {turn.status === 'explained' && (
        <div className="max-w-prose space-y-3">
          <p>{response.message}</p>
          {response.suggested_question && (
            <button
              type="button"
              onClick={() => onAsk(response.suggested_question)}
              disabled={busy}
              className="rounded-lg border border-line px-3 py-1.5 text-left text-sm text-accent hover:border-faint disabled:opacity-40"
            >
              Ask: {response.suggested_question}
            </button>
          )}
        </div>
      )}
      {turn.status === 'answered' && (
        <Answer response={response} database={turn.database} feedback={turn.feedback} onRate={onRate} />
      )}
    </section>
  )
}
