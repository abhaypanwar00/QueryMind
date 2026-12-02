import { useState } from 'react'

import Answer from './Answer.jsx'
import Clarify from './Clarify.jsx'
import Icon from './Icon.jsx'
import { describeError } from '../errors.js'
import MessageActions, { EditBox } from './MessageActions.jsx'
import { ChangeCard, FollowUpChips, ReplyButtons } from './ReplyActions.jsx'
import Progress from './Progress.jsx'
import { refineAnswer, suggestFollowUps } from '../api.js'

// When asking failed: what went wrong in plain words, and Try again.
function ErrorCard({ message, onRetry, busy }) {
  const { kind, title, detail } = describeError(message)
  return (
    <div
      role="alert"
      aria-label={title}
      className="qm-fade-in flex max-w-xl items-start gap-3 rounded-xl border border-danger/25 bg-danger/5 px-4 py-3"
    >
      <Icon name={kind === 'offline' ? 'link' : 'info'} className="mt-0.5 size-4 shrink-0 text-danger" />
      <div className="min-w-0 flex-1 space-y-1">
        <p className="text-sm font-medium">{title}</p>
        <p className="text-sm text-muted">{detail}</p>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            disabled={busy}
            className="mt-1.5 inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-1 text-sm hover:border-faint disabled:opacity-40"
          >
            <Icon name="retry" className="size-3.5" />
            Try again
          </button>
        )}
      </div>
    </div>
  )
}

// A question stopped before its answer arrived, with Try again.
function StoppedNote({ onRetry, busy }) {
  return (
    <div role="note" aria-label="Stopped" className="qm-fade-in flex items-center gap-3 text-sm text-muted">
      <span>Stopped.</span>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          disabled={busy}
          className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1 hover:border-faint hover:text-fg disabled:opacity-40"
        >
          <Icon name="retry" className="size-3.5" />
          Try again
        </button>
      )}
    </div>
  )
}

// A question QueryMind will not answer from this data: why, calmly.
function DeclinedCard({ message }) {
  return (
    <div
      role="note"
      aria-label="I can't answer this"
      className="qm-fade-in flex max-w-xl items-start gap-3 rounded-xl border border-line bg-sunken/60 px-4 py-3"
    >
      <Icon name="info" className="mt-0.5 size-4 shrink-0 text-muted" />
      <div className="min-w-0 space-y-1">
        <p className="text-sm font-medium">I can&apos;t answer this</p>
        <p className="text-sm text-muted">{message}</p>
      </div>
    </div>
  )
}

// One question (with its actions and versions) and everything QueryMind said about it.
export default function Turn({
  turn,
  onChoose,
  onEdit,
  onRetryQuestion,
  onSwitchVersion,
  onBranch,
  onRetryWith,
  onAsk,
  onDraft,
  onRetry,
  onForgetChoice = null, // forget a saved choice by id (returns a promise)
  busy = false,
  readOnly = false, // a shared chat: shown as it is, nothing to change or ask
}) {
  const { response } = turn
  const [editing, setEditing] = useState(false)
  const [change, setChange] = useState(null) // after Retry: {loading} | {clarification} | {error}
  const [followUps, setFollowUps] = useState(null) // {loading} | {questions} | {error}
  const understood = response?.interpreted_question

  // What the person saw, for the model to reason about.
  const answered = () => ({
    question: turn.question,
    database: turn.database,
    understood: understood ?? null,
    sql: response?.sql ?? null,
    summary: response?.explanation?.summary ?? '',
    assumptions: response?.explanation?.assumptions ?? [],
  })

  async function retry() {
    setChange({ loading: true })
    try {
      setChange({ clarification: await refineAnswer(answered()) })
    } catch (error) {
      setChange({ error: error.message })
    }
  }

  async function suggest() {
    setFollowUps({ loading: true })
    try {
      setFollowUps({ questions: (await suggestFollowUps(answered())).questions })
    } catch (error) {
      setFollowUps({ error: error.message })
    }
  }
  return (
    <section aria-live="polite" className="qm-fade-in space-y-4">
      <div className="group/question flex flex-col items-end gap-1.5">
        {editing ? (
          <EditBox
            question={turn.question}
            onCancel={() => setEditing(false)}
            onSend={(question) => {
              setEditing(false)
              onEdit(question)
            }}
          />
        ) : (
          <h2 className="max-w-[85%] rounded-2xl rounded-tr-md bg-selected px-4 py-2.5 text-[15px] font-normal break-words whitespace-pre-wrap sm:max-w-[70%]">
            {turn.question}
          </h2>
        )}
        {!editing && (
          <MessageActions
            readOnly={readOnly}
            turn={turn}
            understood={understood}
            busy={busy}
            onEdit={() => setEditing(true)}
            onRetry={onRetryQuestion}
            onBranch={onBranch}
            onSwitchVersion={onSwitchVersion}
          />
        )}
      </div>

      <div>
        <div className="min-w-0 space-y-4">
          {turn.status === 'loading' && <Progress steps={turn.steps ?? []} since={turn.startedAt ?? null} />}
          {turn.status === 'error' && <ErrorCard message={turn.error} onRetry={onRetry} busy={busy} />}
          {turn.status === 'stopped' && <StoppedNote onRetry={onRetry} busy={busy} />}
          {turn.status === 'clarify' &&
            (readOnly ? (
              <p className="text-sm text-muted">QueryMind asked: {response.clarification.question}</p>
            ) : (
              <Clarify clarification={response.clarification} onChoose={onChoose} />
            ))}
          {turn.status === 'declined' && <DeclinedCard message={response.message} />}
          {turn.status === 'explained' && (
            <div className="max-w-prose space-y-3">
              <p>{response.message}</p>
              {response.suggested_question && !readOnly && (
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
            <>
              <Answer
                response={response}
                question={turn.question}
                database={turn.database}
                onAsk={readOnly ? null : onAsk}
                onDraft={readOnly ? null : onDraft}
                onForgetChoice={readOnly ? null : onForgetChoice}
                readOnly={readOnly}
                actions={readOnly ? null : <ReplyButtons busy={busy} onBranch={onBranch} onRetry={retry} onFollowUps={suggest} />}
              />
              {change && (
                <ChangeCard
                  state={change}
                  onClose={() => setChange(null)}
                  onChoose={(choice) => {
                    setChange(null)
                    onRetryWith(choice)
                  }}
                />
              )}
              {followUps && (
                <FollowUpChips
                  state={followUps}
                  busy={busy}
                  onAsk={(question) => {
                    setFollowUps(null) // asked: the question now appears below, so the chips go
                    onAsk(question)
                  }}
                />
              )}
            </>
          )}
        </div>
      </div>
    </section>
  )
}
