import Icon from './Icon.jsx'

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

function Section({ title, children }) {
  return (
    <>
      <h2 className="mt-6 mb-1 px-2 text-xs font-medium text-muted">{title}</h2>
      {children}
    </>
  )
}

// Navigation: new chat, saved chats, databases and settings. A drawer on phones.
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
  user = null,
}) {
  const own = chats.filter((chat) => chat.database === database)
  return (
    <>
      {open && <div aria-hidden="true" onClick={onClose} className="fixed inset-0 z-30 bg-black/30 md:hidden" />}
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

        <div className="min-h-0 flex-1 overflow-y-auto">
          {own.length > 0 && (
            <Section title="Chats">
              <ul className="space-y-0.5">
                {own.map((chat) => (
                  <li key={chat.id} className="group flex items-center">
                    <button
                      type="button"
                      onClick={() => onOpenChat(chat.id)}
                      aria-current={chat.id === activeChat ? 'true' : undefined}
                      className={`min-w-0 flex-1 truncate rounded-lg px-2 py-1.5 text-left text-sm ${
                        chat.id === activeChat ? 'bg-surface shadow-sm' : 'text-muted hover:text-fg'
                      }`}
                    >
                      {chat.title}
                    </button>
                    <button
                      type="button"
                      onClick={() => onDeleteChat(chat.id)}
                      aria-label={`Delete chat: ${chat.title}`}
                      className="px-1 text-faint opacity-0 group-hover:opacity-100 hover:text-fg focus:opacity-100"
                    >
                      <Icon name="close" className="size-3.5" />
                    </button>
                  </li>
                ))}
              </ul>
            </Section>
          )}

          <Section title="Databases">
            <ul className="space-y-0.5">
              {databases.map((db) => (
                <li key={db.id}>
                  <button
                    type="button"
                    onClick={() => onSelectDatabase(db.id)}
                    aria-current={db.id === database ? 'true' : undefined}
                    className={`w-full truncate rounded-lg px-2 py-1.5 text-left text-sm ${
                      db.id === database ? 'font-medium text-fg' : 'text-muted hover:text-fg'
                    }`}
                  >
                    {db.name}
                    <span className="ml-1 text-xs font-normal text-faint">
                      · {db.tables} {db.tables === 1 ? 'table' : 'tables'}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            {onAddDatabase && (
              <button
                type="button"
                onClick={onAddDatabase}
                className="mt-1 flex w-full items-center gap-2 rounded-lg px-2 py-1.5 text-left text-sm text-muted hover:text-fg"
              >
                <Icon name="plus" className="size-3.5" />
                Add database
              </button>
            )}
          </Section>
        </div>

        <div className="space-y-1 border-t border-line px-1 pt-3">
          {user && (
            <p className="truncate px-1 py-1 text-sm" title={user.email ?? undefined}>
              {user.name ?? user.email}
            </p>
          )}
          <button type="button" onClick={onSettings} className="block w-full px-1 py-1 text-left text-sm text-muted hover:text-fg">
            Settings
          </button>
          <a href="/docs" className="block px-1 py-1 text-sm text-muted hover:text-fg">
            API documentation
          </a>
        </div>
      </nav>
    </>
  )
}
