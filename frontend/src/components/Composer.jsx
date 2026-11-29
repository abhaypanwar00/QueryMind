import { useState } from 'react'

// The question box. Enter asks; Shift+Enter adds a new line.
export default function Composer({ onAsk, disabled }) {
  const [text, setText] = useState('')

  function submit(event) {
    event.preventDefault()
    const question = text.trim()
    if (!question || disabled) return
    onAsk(question)
    setText('')
  }

  return (
    <form onSubmit={submit} className="flex items-end gap-2">
      <label htmlFor="question" className="sr-only">
        Question
      </label>
      <textarea
        id="question"
        rows={1}
        value={text}
        onChange={(event) => setText(event.target.value)}
        onKeyDown={(event) => {
          if (event.key === 'Enter' && !event.shiftKey) submit(event)
        }}
        placeholder="Ask a question about your data"
        className="min-h-11 flex-1 resize-none rounded-lg border border-neutral-300 px-3 py-2.5 text-sm outline-none focus:border-neutral-500"
      />
      <button
        type="submit"
        disabled={disabled || !text.trim()}
        className="h-11 rounded-lg bg-blue-600 px-4 text-sm font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-neutral-300"
      >
        Ask
      </button>
    </form>
  )
}
