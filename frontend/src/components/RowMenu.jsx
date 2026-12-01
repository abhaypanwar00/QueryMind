import { useCallback, useRef, useState } from 'react'

import Icon from './Icon.jsx'
import PopMenu, { placeMenu } from './PopMenu.jsx'

const MENU_WIDTH = 208
const ITEM_HEIGHT = 34

// A ⋯ button with a menu of `items` ({icon, label, onSelect, danger}) below it (above near the
// bottom of the screen).
export default function RowMenu({ label, menuLabel, items, className = '' }) {
  const [at, setAt] = useState(null) // where the menu is, while open
  const button = useRef(null)

  function toggle() {
    if (at) return setAt(null)
    setAt(placeMenu(button.current.getBoundingClientRect(), MENU_WIDTH, items.length * ITEM_HEIGHT + 8))
  }

  // Closing with Escape puts focus back on the ⋯ button.
  const close = useCallback((refocus) => {
    setAt(null)
    if (refocus) button.current?.focus()
  }, [])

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
      {at && <PopMenu at={at} label={menuLabel} items={items} width={MENU_WIDTH} onClose={close} ignore={button} />}
    </>
  )
}
