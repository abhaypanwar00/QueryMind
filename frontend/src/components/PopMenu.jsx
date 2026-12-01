import { useEffect, useRef } from 'react'

import Icon from './Icon.jsx'

const GAP = 8 // between what was clicked and the menu

// Where a menu of `width` × `height` goes for an `anchor` box ({left, right, top, bottom}): below
// it, or above when there is no room below; right-aligned to it and kept on screen.
export function placeMenu(anchor, width, height, align = 'right') {
  const below = anchor.bottom + GAP
  const up = below + height > window.innerHeight
  const top = up ? Math.max(8, anchor.top - height - GAP) : below
  const start = align === 'right' ? anchor.right - width : anchor.left
  return { top, up, left: Math.max(8, Math.min(start, window.innerWidth - width - 8)) }
}

// The box a click came from: the clicked element, or the pointer for clicks on drawn shapes.
export function anchorOf(event) {
  const target = event?.currentTarget
  if (target instanceof HTMLElement) return target.getBoundingClientRect()
  const x = event?.clientX ?? 0
  const y = event?.clientY ?? 0
  return { left: x, right: x, top: y, bottom: y }
}

// A menu at a fixed place on screen (so a scrolling list never clips it): an optional `header`, then
// `items` ({icon, label, onSelect, danger}). Arrow keys move between items; Escape, a click
// elsewhere or resizing the window closes it.
export default function PopMenu({ at, label, header = null, items, width, onClose, ignore = null }) {
  const menu = useRef(null)

  useEffect(() => {
    menu.current?.querySelector('[role="menuitem"]')?.focus()
    const outside = (event) => {
      if (!menu.current?.contains(event.target) && !ignore?.current?.contains(event.target)) onClose(false)
    }
    const close = () => onClose(false)
    document.addEventListener('mousedown', outside)
    window.addEventListener('resize', close)
    return () => {
      document.removeEventListener('mousedown', outside)
      window.removeEventListener('resize', close)
    }
  }, [onClose, ignore])

  function onKeyDown(event) {
    const entries = [...(menu.current?.querySelectorAll('[role="menuitem"]') ?? [])]
    const index = entries.indexOf(document.activeElement)
    if (event.key === 'Escape') {
      event.stopPropagation()
      onClose(true)
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      entries[(index + (event.key === 'ArrowDown' ? 1 : -1) + entries.length) % entries.length]?.focus()
    }
  }

  return (
    <div
      ref={menu}
      role="menu"
      aria-label={label}
      onKeyDown={onKeyDown}
      style={{ top: at.top, left: at.left, width }}
      className={`fixed z-50 rounded-lg border border-line bg-surface p-1 shadow-lg ${at.up ? 'qm-menu-up' : 'qm-menu'}`}
    >
      {header && <div className="border-b border-line px-2.5 pt-1 pb-2 text-xs text-muted">{header}</div>}
      {items.map((entry) => (
        <button
          key={entry.label}
          type="button"
          role="menuitem"
          tabIndex={-1}
          onClick={() => {
            onClose(false)
            entry.onSelect()
          }}
          className={`flex w-full items-start gap-2.5 rounded-md px-2.5 py-1.5 text-left text-sm hover:bg-selected focus:outline-none focus-visible:bg-selected ${
            entry.danger ? 'text-danger' : ''
          }`}
        >
          <Icon name={entry.icon} className={`mt-0.5 size-4 shrink-0 ${entry.danger ? '' : 'text-muted'}`} />
          <span className="min-w-0">{entry.label}</span>
        </button>
      ))}
    </div>
  )
}
