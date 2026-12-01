import { useEffect, useState } from 'react'

import { getShared } from '../api.js'
import { ChatPlaceholder } from './Shimmer.jsx'
import Turn from './Turn.jsx'

const noop = () => {}

// A chat someone shared (/shared/<token>), read-only: its questions and answers as they were, with
// nothing to change, retry or download. "Go to QueryMind" leads to your own chats.
export default function SharedChat({ token }) {
  const [chat, setChat] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    getShared(token)
      .then(setChat)
      .catch((problem) => setError(problem.message))
  }, [token])

  const day = chat
    ? new Date(chat.updated_at).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
    : ''
  return (
    <div className="min-h-dvh">
      <header className="sticky top-0 z-10 flex h-12 items-center gap-3 border-b border-line bg-surface/90 px-4 backdrop-blur md:px-8">
        <span className="font-semibold tracking-tight">QueryMind</span>
        <span className="min-w-0 flex-1 truncate text-xs text-faint">
          {chat ? `Shared chat · ${chat.database} · ${day}` : 'Shared chat'}
        </span>
        <a href="/" className="rounded-lg border border-line px-3 py-1 text-sm hover:border-faint">
          Go to QueryMind
        </a>
      </header>
      <main className="mx-auto max-w-5xl px-4 py-8 md:px-8">
        {error ? (
          <div className="qm-fade-in mx-auto max-w-md py-16 text-center">
            <p className="font-medium">{error}</p>
            <p className="mt-2 text-sm text-muted">Ask the person who shared it for a new link.</p>
          </div>
        ) : !chat ? (
          <ChatPlaceholder />
        ) : (
          <div className="qm-fade-in space-y-12">
            <h1 className="text-2xl font-semibold tracking-tight">{chat.title}</h1>
            {chat.turns.map((turn, i) => (
              <Turn
                key={turn.id ?? i}
                turn={{ clarifications: [], ...turn, database: turn.database ?? chat.database }}
                readOnly
                onChoose={noop}
                onEdit={noop}
                onRetryQuestion={noop}
                onSwitchVersion={noop}
                onBranch={noop}
                onRetryWith={noop}
                onAsk={null}
                onDraft={null}
              />
            ))}
          </div>
        )}
      </main>
    </div>
  )
}
