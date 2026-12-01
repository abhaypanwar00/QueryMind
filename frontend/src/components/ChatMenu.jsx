import { useEffect, useRef, useState } from 'react'

import Icon from './Icon.jsx'

const MENU_WIDTH = 176

// The ⋯ button on a chat: Pin or Unpin, Rename, Delete. The menu is placed with fixed
// coordinates, so the scrolling chat list never clips it.
export default function ChatMenu({ chat, onPin, onRename, onDelete, className = '' }) {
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
    const below = box.bottom + 4
    const top = below + 120 > window.innerHeight ? Math.max(8, box.top - 124) : below
    setAt({ top, left: Math.max(8, Math.min(box.right - MENU_WIDTH, window.innerWidth - MENU_WIDTH - 8)) })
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
        aria-label={`Options for chat: ${chat.title}`}
        className={`rounded-md p-1 text-muted hover:bg-fg/10 hover:text-fg ${at ? 'bg-fg/10 text-fg opacity-100' : ''} ${className}`}
      >
        <Icon name="dots" className="size-4" strokeWidth={3} />
      </button>
      {at && (
        <div
          ref={menu}
          role="menu"
          aria-label={`Options for ${chat.title}`}
          onKeyDown={onKeyDown}
          style={{ top: at.top, left: at.left, width: MENU_WIDTH }}
          className="fixed z-50 rounded-lg border border-line bg-surface p-1 shadow-lg"
        >
          <button type="button" role="menuitem" tabIndex={-1} onClick={choose(onPin)} className={item}>
            <Icon name="pin" className="size-4 text-muted" />
            {chat.pinned ? 'Unpin' : 'Pin'}
          </button>
          <button type="button" role="menuitem" tabIndex={-1} onClick={choose(onRename)} className={item}>
            <Icon name="edit" className="size-4 text-muted" />
            Rename
          </button>
          <button
            type="button"
            role="menuitem"
            tabIndex={-1}
            onClick={choose(onDelete)}
            className={`${item} text-danger`}
          >
            <Icon name="trash" className="size-4" />
            Delete
          </button>
        </div>
      )}
    </>
  )
}
