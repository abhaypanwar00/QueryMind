import { useEffect, useRef } from 'react'

import { THEMES } from '../theme.js'

const SIZES = [0, 1, 2, 3, 5, 8, 10, 15, 20]

function Segmented({ label, options, value, onChange }) {
  return (
    <div role="radiogroup" aria-label={label} className="flex rounded-lg border border-line p-0.5 text-sm">
      {options.map((option) => (
        <button
          key={option}
          type="button"
          role="radio"
          aria-checked={value === option}
          onClick={() => onChange(option)}
          className={`flex-1 rounded-md px-2 py-1 capitalize ${
            value === option ? 'bg-sunken text-fg' : 'text-muted hover:text-fg'
          }`}
        >
          {option}
        </button>
      ))}
    </div>
  )
}

// Theme and conversation memory. `memory` is null when following the recommendation.
export default function Settings({ open, onClose, theme, onTheme, memory, onMemory, health }) {
  const dialog = useRef(null)
  useEffect(() => {
    const box = dialog.current
    if (!box) return
    if (open && !box.open) box.showModal?.()
    if (!open && box.open) box.close?.()
  }, [open])

  const advice = health?.memory
  const recommended = advice?.recommended ?? advice?.default ?? 5
  const current = memory ?? recommended
  const sizes = [...new Set([...SIZES, recommended])].sort((a, b) => a - b)
  const label = (size) =>
    `${size === 0 ? 'Off' : `Last ${size} question${size === 1 ? '' : 's'}`}${size === recommended ? ' (recommended)' : ''}`

  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && onClose()}
      aria-label="Settings"
      className="m-auto w-full max-w-md rounded-xl border border-line bg-surface p-0 text-fg backdrop:bg-black/40"
    >
      <div className="space-y-6 p-5">
        <div className="flex items-center justify-between">
          <h2 className="font-medium">Settings</h2>
          <button type="button" onClick={onClose} className="text-sm text-muted hover:text-fg">
            Done
          </button>
        </div>

        <section className="space-y-2">
          <h3 className="text-sm font-medium">Theme</h3>
          <Segmented label="Theme" options={THEMES} value={theme} onChange={onTheme} />
        </section>

        <section className="space-y-2">
          <label htmlFor="memory" className="block text-sm font-medium">
            Conversation memory
          </label>
          <p className="text-sm text-muted">
            How many earlier questions QueryMind remembers, so follow-ups like "and in 2026?" make sense.
            Each one makes every request a little larger.
          </p>
          <select
            id="memory"
            value={current}
            onChange={(event) => {
              const size = Number(event.target.value)
              onMemory(size === recommended ? null : size)
            }}
            className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm"
          >
            {sizes.map((size) => (
              <option key={size} value={size}>
                {label(size)}
              </option>
            ))}
          </select>
          {advice && (
            <p className="text-xs text-muted">
              Recommended for {health.primary_model} on a {advice.plan} plan: {recommended}. {advice.reason}
            </p>
          )}
        </section>
      </div>
    </dialog>
  )
}
