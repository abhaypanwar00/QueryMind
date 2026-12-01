import { groupChatsByDate } from '../chats.js'
import AccountMenu from './AccountMenu.jsx'
import DatabasePicker from './DatabasePicker.jsx'
import Icon from './Icon.jsx'

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

// Navigation, a drawer on phones: the current database (with a picker), a new chat, that
// database's chats by date, and the account menu at the bottom.
export default function Sidebar({
  open,
  onClose,
  databases,
  database,
  onSelectDatabase,
  chats,
  activeChat,
  onOpenChat,
  onDeleteChat,
  onNewChat,
  onAddDatabase,
  onSettings,
  onSignOut = null,
  user = null,
  demo = false,
  version = null,
}) {
  const current = databases.find((db) => db.id === database)
  const groups = groupChatsByDate(chats.filter((chat) => chat.database === database))
  return (
    <>
      {open && <div aria-hidden="true" onClick={onClose} className="fixed inset-0 z-30 bg-black/30 md:hidden" />}
      <nav
        aria-label="Sidebar"
        className={`fixed inset-y-0 left-0 z-40 flex w-72 flex-col border-r border-line bg-sunken p-3 transition-transform md:static md:w-64 md:translate-x-0 ${
          open ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="mb-3 flex items-center justify-between px-1 pt-1">
          <span className="font-semibold tracking-tight">QueryMind</span>
          <button type="button" onClick={onClose} aria-label="Close menu" className="text-muted hover:text-fg md:hidden">
            <Icon name="close" />
          </button>
        </div>

        <DatabasePicker
          databases={databases}
          database={database}
          onSelect={onSelectDatabase}
          onAdd={onAddDatabase}
          demo={demo}
        />

        <button
          type="button"
          onClick={onNewChat}
          className="mt-2 flex items-center gap-2 rounded-lg px-2.5 py-2 text-sm hover:bg-surface"
        >
          <Icon name="plus" />
          New chat
          <kbd className="ml-auto hidden font-sans text-xs text-faint md:inline">{isMac ? '⌘K' : 'Ctrl K'}</kbd>
        </button>

        <div className="-mx-1 mt-2 min-h-0 flex-1 overflow-y-auto px-1" aria-label="Chats" role="region">
          {groups.length === 0 && current && (
            <p className="px-2.5 py-2 text-xs text-muted">
              No chats about {current.name} yet. Ask a question to start one.
            </p>
          )}
          {groups.map((group) => (
            <section key={group.label} aria-label={group.label} className="mb-3">
              <h2 className="px-2.5 pb-1 text-xs font-medium text-faint">{group.label}</h2>
              <ul className="space-y-0.5">
                {group.chats.map((chat) => (
                  <li key={chat.id} className="group relative flex items-center">
                    <button
                      type="button"
                      onClick={() => onOpenChat(chat.id)}
                      aria-current={chat.id === activeChat ? 'true' : undefined}
                      title={chat.title}
                      className={`min-w-0 flex-1 truncate rounded-lg py-1.5 pr-8 pl-2.5 text-left text-sm ${
                        chat.id === activeChat ? 'bg-surface text-fg shadow-sm' : 'text-muted hover:bg-surface/60 hover:text-fg'
                      }`}
                    >
                      {chat.title}
                    </button>
                    <button
                      type="button"
                      onClick={() => onDeleteChat(chat.id)}
                      aria-label={`Delete chat: ${chat.title}`}
                      className="absolute right-1.5 rounded p-1 text-faint opacity-0 group-hover:opacity-100 hover:text-danger focus:opacity-100 [@media(hover:none)]:opacity-100"
                    >
                      <Icon name="trash" className="size-3.5" />
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>

        <div className="border-t border-line pt-2">
          <AccountMenu user={user} onSettings={onSettings} onSignOut={onSignOut} version={version} />
        </div>
      </nav>
    </>
  )
}
