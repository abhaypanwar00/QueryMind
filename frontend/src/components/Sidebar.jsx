import { THEMES } from '../theme.js'
import Icon from './Icon.jsx'

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

function ThemeSwitch({ theme, onChange }) {
  return (
    <div role="radiogroup" aria-label="Theme" className="flex rounded-lg border border-line p-0.5 text-xs">
      {THEMES.map((option) => (
        <button
          key={option}
          type="button"
          role="radio"
          aria-checked={theme === option}
          onClick={() => onChange(option)}
          className={`flex-1 rounded-md px-2 py-1 capitalize ${
            theme === option ? 'bg-surface text-fg shadow-sm' : 'text-muted hover:text-fg'
          }`}
        >
          {option}
        </button>
      ))}
    </div>
  )
}

// Navigation: new chat, databases and settings. A fixed column on wide screens, a drawer on phones.
export default function Sidebar({ open, onClose, databases, database, onSelect, onNewChat, theme, onTheme }) {
  return (
    <>
      {open && (
        <div aria-hidden="true" onClick={onClose} className="fixed inset-0 z-30 bg-black/30 md:hidden" />
      )}
      <nav
        aria-label="Sidebar"
        className={`fixed inset-y-0 left-0 z-40 flex w-64 flex-col border-r border-line bg-sunken p-3 transition-transform md:static md:translate-x-0 ${
          open ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="mb-4 flex items-center justify-between px-2 pt-1">
          <span className="font-semibold">QueryMind</span>
          <button type="button" onClick={onClose} aria-label="Close menu" className="text-muted hover:text-fg md:hidden">
            <Icon name="close" />
          </button>
        </div>

        <button
          type="button"
          onClick={onNewChat}
          className="flex items-center gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-sm hover:border-faint"
        >
          <Icon name="plus" />
          New chat
          <kbd className="ml-auto hidden font-sans text-xs text-faint md:inline">{isMac ? '⌘K' : 'Ctrl K'}</kbd>
        </button>

        <h2 className="mt-6 mb-1 px-2 text-xs font-medium text-muted">Databases</h2>
        <ul className="space-y-0.5 overflow-y-auto">
          {databases.map((db) => (
            <li key={db.name}>
              <button
                type="button"
                onClick={() => onSelect(db.name)}
                aria-current={db.name === database ? 'true' : undefined}
                className={`w-full rounded-lg px-2 py-1.5 text-left text-sm ${
                  db.name === database ? 'bg-surface font-medium shadow-sm' : 'text-muted hover:text-fg'
                }`}
              >
                {db.name}
                <span className="block text-xs font-normal text-faint">{db.tables} tables</span>
              </button>
            </li>
          ))}
        </ul>

        <div className="mt-auto space-y-3 px-1 pt-4">
          <ThemeSwitch theme={theme} onChange={onTheme} />
          <a href="/docs" className="block px-1 text-xs text-muted hover:text-fg">
            API documentation
          </a>
        </div>
      </nav>
    </>
  )
}
