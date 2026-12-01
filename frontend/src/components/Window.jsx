import { useId } from 'react'

import { useModal } from './Dialog.jsx'
import Icon from './Icon.jsx'

// Shared styles for controls inside a window.
export const BUTTON = 'rounded-lg border border-line px-3 py-1.5 text-sm hover:border-faint disabled:opacity-40'
export const PRIMARY =
  'rounded-lg bg-accent px-4 py-1.5 text-sm font-medium text-on-accent hover:bg-accent-hover disabled:bg-line disabled:text-faint'
export const FIELD = 'w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm'

// A group of rows under a small heading.
export function Group({ title, children }) {
  return (
    <section className="mb-8 last:mb-0">
      {title && <h3 className="mb-1 text-sm font-medium">{title}</h3>}
      <div className="divide-y divide-line border-y border-line">{children}</div>
    </section>
  )
}

// One setting or field: what it is on the left, its control on the right (stacked on narrow screens).
export function Row({ label, description, children, htmlFor }) {
  const Label = htmlFor ? 'label' : 'p'
  return (
    <div className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between sm:gap-8">
      <div className="min-w-0 max-w-md">
        <Label htmlFor={htmlFor} className="block text-sm">
          {label}
        </Label>
        {description && <p className="mt-0.5 text-xs text-muted">{description}</p>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  )
}

// A short note in a tinted box.
export function Note({ children }) {
  return (
    <p className="flex gap-2 rounded-lg bg-sunken px-3 py-2.5 text-xs text-muted">
      <Icon name="info" className="size-4 shrink-0" />
      <span>{children}</span>
    </p>
  )
}

// Its size from a phone up (full screen below that): `wide` for content that needs the room, like
// the schema map.
const SIZES = {
  normal: 'md:h-[min(600px,90dvh)] md:w-[min(56rem,calc(100%-2rem))]',
  wide: 'md:h-[min(860px,92dvh)] md:w-[min(76rem,calc(100%-2rem))]',
}

// A large modal window, like Settings: a title and tabs on the left (a row of tabs on phones), the
// chosen tab's title with a close button on the right, and its content scrolling below. `label`
// names it for screen readers when it differs from the title; `footer(tab)` is a bar fixed below
// the content (or nothing); `size` is `normal` or `wide`.
export default function Window({ open, onClose, title, label, closeLabel, tabs, tab, onTab, footer, size = 'normal', children }) {
  const { ref: dialog, shown, onCancel } = useModal(open, onClose)
  const id = useId()
  const active = tabs.find((t) => t.id === tab) ?? tabs[0]

  return (
    <dialog
      ref={dialog}
      onCancel={onCancel}
      onClose={() => open && onClose()}
      onClick={(event) => event.target === dialog.current && onClose()}
      aria-label={label ?? title}
      className={`qm-dialog m-auto h-dvh max-h-none w-full max-w-none border-line bg-surface p-0 text-fg backdrop:bg-black/50 md:rounded-xl md:border ${SIZES[size]}`}
    >
      {shown && (
        <div className="flex h-full flex-col md:flex-row">
          <div className="shrink-0 border-b border-line bg-sunken md:w-56 md:border-r md:border-b-0">
            <h2 className="px-5 pt-4 pb-2 text-lg font-semibold tracking-tight md:pt-5 md:pb-4">{title}</h2>
            <div
              role="tablist"
              aria-label={`${title} sections`}
              aria-orientation="vertical"
              className="flex gap-1 overflow-x-auto px-3 pb-2 md:flex-col md:px-2"
            >
              {tabs.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  id={`${id}-tab-${t.id}`}
                  aria-selected={t.id === active.id}
                  aria-controls={`${id}-panel`}
                  onClick={() => onTab?.(t.id)}
                  className={`flex shrink-0 items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm ${
                    t.id === active.id ? 'bg-selected font-medium text-fg' : 'text-muted hover:bg-selected/60 hover:text-fg'
                  }`}
                >
                  <Icon name={t.icon} className="size-4" />
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex min-h-0 min-w-0 flex-1 flex-col">
            <div className="flex items-center justify-between px-6 pt-5 pb-3">
              <h2 className="text-base font-medium">{active.label}</h2>
              <button
                type="button"
                onClick={onClose}
                aria-label={closeLabel}
                className="rounded-md p-1 text-muted hover:bg-sunken hover:text-fg"
              >
                <Icon name="close" className="size-5" />
              </button>
            </div>
            <div
              id={`${id}-panel`}
              role="tabpanel"
              aria-labelledby={`${id}-tab-${active.id}`}
              className="min-h-0 flex-1 overflow-y-auto px-6 pb-6"
            >
              {children(active.id)}
            </div>
            {footer?.(active.id)}
          </div>
        </div>
      )}
    </dialog>
  )
}
