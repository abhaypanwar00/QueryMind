import { useState } from 'react'

import Answer from './Answer.jsx'
import Clarify from './Clarify.jsx'
import Icon from './Icon.jsx'
import MessageActions, { EditBox } from './MessageActions.jsx'
import { ChangeCard, FollowUpChips, ReplyButtons } from './ReplyActions.jsx'
import Progress from './Progress.jsx'
import { refineAnswer, suggestFollowUps } from '../api.js'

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
  onRetry,
  busy = false,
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
    <section aria-live="polite" className="space-y-4">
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
        {(understood || turn.clarifications.length > 0) && !editing && (
          <div className="flex max-w-[85%] flex-col items-end gap-1 sm:max-w-[70%]">
            {understood && (
              <p className="flex gap-1.5 text-right text-xs text-muted">
                <span aria-hidden="true" className="text-faint">
                  ↳
                </span>
                <span>
                  <span className="text-faint">Understood as:</span> {understood}
                </span>
              </p>
            )}
            {turn.clarifications.length > 0 && (
              <p className="flex flex-wrap items-center justify-end gap-1 text-xs">
                <span className="text-faint">Chose</span>
                {turn.clarifications.map((choice) => (
                  <span key={choice} className="rounded-full border border-line bg-surface px-2 py-0.5 text-muted">
                    {choice}
                  </span>
                ))}
              </p>
            )}
          </div>
        )}
        {!editing && (
          <MessageActions
            turn={turn}
            busy={busy}
            onEdit={() => setEditing(true)}
            onRetry={onRetryQuestion}
            onBranch={onBranch}
            onSwitchVersion={onSwitchVersion}
          />
        )}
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
            <>
              <Answer
                response={response}
                question={turn.question}
                database={turn.database}
                actions={<ReplyButtons busy={busy} onBranch={onBranch} onRetry={retry} onFollowUps={suggest} />}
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
