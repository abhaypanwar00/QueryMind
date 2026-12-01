import { useEffect, useRef, useState } from 'react'

import Icon from './Icon.jsx'

const MENU_WIDTH = 208
const ITEM_HEIGHT = 34
const GAP = 8 // between the ⋯ button and its menu

// A ⋯ button with a menu of `items` ({icon, label, onSelect, danger}). The menu is placed with fixed
// coordinates, so a scrolling list never clips it.
export default function RowMenu({ label, menuLabel, items, className = '' }) {
  const [at, setAt] = useState(null) // {top, left} while open
  const button = useRef(null)
  const menu = useRef(null)

  useEffect(() => {
    if (!at) return
    menu.current?.querySelector('[role="menuitem"]')?.focus()
    const outside = (event) => {
      if (!menu.current?.contains(event.target) && !button.current?.contains(event.target)) setAt(null)
    }
    const close = () => setAt(null)
    document.addEventListener('mousedown', outside)
    window.addEventListener('resize', close)
    return () => {
      document.removeEventListener('mousedown', outside)
      window.removeEventListener('resize', close)
    }
  }, [at])

  function toggle() {
    if (at) return setAt(null)
    const box = button.current.getBoundingClientRect()
    const height = items.length * ITEM_HEIGHT + 8
    const below = box.bottom + GAP
    const up = below + height > window.innerHeight
    const top = up ? Math.max(8, box.top - height - GAP) : below
    setAt({ top, up, left: Math.max(8, Math.min(box.right - MENU_WIDTH, window.innerWidth - MENU_WIDTH - 8)) })
  }

  function close() {
    setAt(null)
    button.current?.focus()
  }

  function onKeyDown(event) {
    const items = [...(menu.current?.querySelectorAll('[role="menuitem"]') ?? [])]
    const index = items.indexOf(document.activeElement)
    if (event.key === 'Escape') {
      event.stopPropagation()
      close()
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      items[(index + (event.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length]?.focus()
    }
  }

  const choose = (action) => () => {
    setAt(null)
    action()
  }
  const item =
    'flex w-full items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left text-sm hover:bg-selected focus:outline-none focus-visible:bg-selected'

  return (
    <>
      <button
        ref={button}
        type="button"
        onClick={toggle}
        aria-haspopup="menu"
        aria-expanded={Boolean(at)}
        aria-label={label}
        className={`rounded-md p-1 text-muted hover:bg-fg/10 hover:text-fg ${at ? 'bg-fg/10 text-fg opacity-100' : ''} ${className}`}
      >
        <Icon name="dots" className="size-4" strokeWidth={3} />
      </button>
      {at && (
        <div
          ref={menu}
          role="menu"
          aria-label={menuLabel}
          onKeyDown={onKeyDown}
          style={{ top: at.top, left: at.left, width: MENU_WIDTH }}
          className={`fixed z-50 rounded-lg border border-line bg-surface p-1 shadow-lg ${at.up ? 'qm-menu-up' : 'qm-menu'}`}
        >
          {items.map((entry) => (
            <button
              key={entry.label}
              type="button"
              role="menuitem"
              tabIndex={-1}
              onClick={choose(entry.onSelect)}
              className={`${item} ${entry.danger ? 'text-danger' : ''}`}
            >
              <Icon name={entry.icon} className={`size-4 ${entry.danger ? '' : 'text-muted'}`} />
              {entry.label}
            </button>
          ))}
        </div>
      )}
    </>
  )
}
