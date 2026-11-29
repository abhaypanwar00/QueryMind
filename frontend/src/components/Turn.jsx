import { useEffect, useState } from 'react'

import Answer from './Answer.jsx'
import Clarify from './Clarify.jsx'

function Thinking() {
  const [seconds, setSeconds] = useState(0)
  useEffect(() => {
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000)
    return () => clearInterval(timer)
  }, [])
  return (
    <p className="text-sm text-neutral-500">
      Working on it{seconds >= 3 ? ` (${seconds}s)` : '…'}
    </p>
  )
}

// One question and everything QueryMind said about it.
export default function Turn({ turn, onChoose, onRate }) {
  const { response } = turn
  return (
    <section aria-live="polite" className="space-y-3 border-b border-neutral-100 pb-8">
      <h2 className="font-medium">{turn.question}</h2>
      {turn.clarifications.length > 0 && (
        <p className="text-xs text-neutral-500">You chose: {turn.clarifications.join(', ')}</p>
      )}
      {turn.status === 'loading' && <Thinking />}
      {turn.status === 'error' && <p className="text-sm text-red-600">{turn.error}</p>}
      {turn.status === 'clarify' && (
        <Clarify clarification={response.clarification} onChoose={onChoose} />
      )}
      {turn.status === 'declined' && (
        <p className="text-sm text-neutral-500">I can't answer this: {response.message}</p>
      )}
      {turn.status === 'answered' && (
        <Answer response={response} feedback={turn.feedback} onRate={onRate} />
      )}
    </section>
  )
}
