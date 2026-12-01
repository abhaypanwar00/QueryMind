import { useEffect, useRef, useState } from 'react'

import Icon from './Icon.jsx'

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

// "Ada Lovelace" -> "AL"; "ada@example.com" -> "A".
export function initials(name) {
  const words = (name ?? '').replace(/@.*/, '').split(/[\s._-]+/).filter(Boolean)
  return (words.length > 1 ? words[0][0] + words.at(-1)[0] : (words[0]?.[0] ?? '?')).toUpperCase()
}

export function Avatar({ name, className = 'size-6 text-[10px]' }) {
  return (
    <span
      aria-hidden="true"
      className={`grid shrink-0 place-items-center rounded-full bg-accent font-medium text-on-accent ${className}`}
    >
      {initials(name)}
    </span>
  )
}

function Item({ icon, children, hint, ...props }) {
  const Tag = props.href ? 'a' : 'button'
  return (
    <Tag
      role="menuitem"
      tabIndex={-1}
      {...(Tag === 'button' ? { type: 'button' } : {})}
      {...props}
      className="flex w-full items-center gap-2.5 rounded-md px-2.5 py-1.5 text-left text-sm hover:bg-selected focus:outline-none focus-visible:bg-selected"
    >
      <Icon name={icon} className="size-4 text-muted" />
      <span className="flex-1">{children}</span>
      {hint && <span className="text-xs text-faint">{hint}</span>}
    </Tag>
  )
}

// The account button at the bottom of the sidebar, with Settings, links and Sign out above it.
export default function AccountMenu({ user, onSettings, onShortcuts = null, onSignOut, version }) {
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  const button = useRef(null)
  const menu = useRef(null)
  const name = user?.name || user?.email || 'Local user'

  useEffect(() => {
    if (!open) return
    menu.current?.querySelector('[role="menuitem"]')?.focus()
    const outside = (event) => box.current && !box.current.contains(event.target) && setOpen(false)
    document.addEventListener('mousedown', outside)
    return () => document.removeEventListener('mousedown', outside)
  }, [open])

  function close() {
    setOpen(false)
    button.current?.focus()
  }

  function onKeyDown(event) {
    if (!open) return
    const items = [...(menu.current?.querySelectorAll('[role="menuitem"]') ?? [])]
    const at = items.indexOf(document.activeElement)
    if (event.key === 'Escape') {
      event.stopPropagation()
      close()
    } else if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault()
      const step = event.key === 'ArrowDown' ? 1 : -1
      items[(at + step + items.length) % items.length]?.focus()
    }
  }

  const choose = (action) => () => {
    setOpen(false)
    action()
  }

  return (
    <div ref={box} className="relative" onKeyDown={onKeyDown}>
      {open && (
        <div
          ref={menu}
          role="menu"
          aria-label="Account"
          className="qm-menu-up absolute inset-x-0 bottom-full z-50 mb-1 rounded-lg border border-line bg-surface p-1 shadow-lg"
        >
          {user?.email && <p className="truncate px-2.5 pt-1.5 pb-1 text-xs text-muted">{user.email}</p>}
          <Item icon="gear" hint={isMac ? '⌘,' : 'Ctrl ,'} onClick={choose(onSettings)}>
            Settings
          </Item>
          {onShortcuts && (
            <Item icon="keyboard" hint="?" onClick={choose(onShortcuts)}>
              Keyboard shortcuts
            </Item>
          )}
          <Item icon="book" href="/docs" target="_blank" rel="noreferrer" onClick={() => setOpen(false)}>
            API documentation
          </Item>
          <Item icon="shield" href="/privacy" target="_blank" rel="noreferrer" onClick={() => setOpen(false)}>
            Privacy
          </Item>
          {onSignOut && (
            <>
              <div role="separator" className="my-1 border-t border-line" />
              <Item icon="signout" onClick={choose(onSignOut)}>
                Sign out
              </Item>
            </>
          )}
          {version && <p className="px-2.5 pt-1 pb-0.5 text-[11px] text-faint">QueryMind {version}</p>}
        </div>
      )}
      <button
        ref={button}
        type="button"
        onClick={() => setOpen(!open)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label={`Account: ${name}`}
        className={`flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left hover:bg-selected ${open ? 'bg-selected' : ''}`}
      >
        <Avatar name={name} />
        <span className="min-w-0 flex-1 truncate text-sm font-medium">{name}</span>
        <Icon name="chevron" className={`size-4 shrink-0 text-faint transition-transform ${open ? 'rotate-180' : ''}`} />
      </button>
    </div>
  )
}
