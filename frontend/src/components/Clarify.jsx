import { useState } from 'react'

// A clarifying question with one button per option, plus a free-text answer.
export default function Clarify({ clarification, onChoose }) {
  const [other, setOther] = useState('')

  return (
    <div className="space-y-3">
      <p className="text-sm">{clarification.question}</p>
      <div className="flex flex-col gap-2">
        {clarification.options.map((option) => (
          <button
            key={option.label}
            type="button"
            onClick={() => onChoose(option.label)}
            className="rounded-lg border border-neutral-300 px-3 py-2 text-left text-sm hover:border-blue-600"
          >
            <span className="font-medium">{option.label}</span>
            {option.description && (
              <span className="block text-neutral-500">{option.description}</span>
            )}
          </button>
        ))}
      </div>
      <form
        className="flex gap-2"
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
          className="flex-1 rounded-lg border border-neutral-300 px-3 py-1.5 text-sm outline-none focus:border-neutral-500"
        />
        <button type="submit" className="rounded-lg px-3 text-sm text-blue-600 hover:underline">
          Answer
        </button>
      </form>
    </div>
  )
}
