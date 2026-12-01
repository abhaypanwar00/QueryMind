import { useState } from 'react'

import { groupChatsByDate } from '../chats.js'
import AccountMenu from './AccountMenu.jsx'
import ChatMenu from './ChatMenu.jsx'
import ConfirmDialog from './ConfirmDialog.jsx'
import Icon from './Icon.jsx'
import RowMenu from './RowMenu.jsx'
import { Loading, Rows } from './Shimmer.jsx'

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)
const SELECTED = 'bg-selected text-fg'
// A chat row is highlighted as a whole: when the pointer is anywhere on it (its ⋯ included) or
// while its menu is open.
const ROW_UNSELECTED =
  'text-muted group-hover:bg-selected/60 group-hover:text-fg group-has-[[aria-expanded=true]]:bg-selected/60 group-has-[[aria-expanded=true]]:text-fg'

// "7 tables · Demo", "1 table · Uploaded", "MySQL · Connected".
export function databaseDetail(db, demo) {
  const tables = `${db.tables} ${db.tables === 1 ? 'table' : 'tables'}`
  if (db.kind === 'connected') return `${db.engine ?? 'Live'} · Connected`
  if (db.kind === 'uploaded') return `${tables} · Uploaded`
  return demo ? `${tables} · Demo` : tables
}

// What a database's ⋯ menu offers: the schema for every database; for one you added, also rename,
// regenerate its description and delete (and, when connected, edit the connection and refresh).
function databaseItems(db, act, startRename) {
  const items = [{ icon: 'map', label: 'Schema', onSelect: () => act.schema(db) }]
  if (db.kind === 'shared') return items
  items.push({ icon: 'edit', label: 'Rename', onSelect: startRename })
  if (db.kind === 'connected') {
    items.push({ icon: 'link', label: 'Edit connection', onSelect: () => act.connection(db) })
    items.push({ icon: 'retry', label: 'Refresh tables', onSelect: () => act.refresh(db) })
  }
  items.push({ icon: 'sparkle', label: 'Regenerate description', onSelect: () => act.describe(db) })
  items.push({ icon: 'trash', label: 'Delete', onSelect: () => act.remove(db), danger: true })
  return items
}

// A database in the box: select it, or open its menu; while renaming, an input in its place.
function DatabaseRow({ db, selected, demo, act }) {
  const [draft, setDraft] = useState(null) // the new name while renaming
  function save() {
    const name = draft?.trim()
    if (name && name !== db.name) act.rename(db, name)
    setDraft(null)
  }
  if (draft !== null) {
    return (
      <li>
        <input
          autoFocus
          value={draft}
          maxLength={100}
          aria-label="Database name"
          onChange={(event) => setDraft(event.target.value)}
          onFocus={(event) => event.target.select()}
          onBlur={save}
          onKeyDown={(event) => {
            if (event.key === 'Enter') save()
            if (event.key === 'Escape') {
              event.stopPropagation()
              setDraft(null)
            }
          }}
          className="w-full rounded-lg border border-accent bg-surface px-2 py-1.5 text-sm outline-none"
        />
      </li>
    )
  }
  return (
    <li className="group relative flex items-center">
      <button
        type="button"
        onClick={() => act.select(db.id)}
        aria-current={selected ? 'true' : undefined}
        title={databaseDetail(db, demo)}
        className={`block min-w-0 flex-1 truncate rounded-lg py-1.5 pr-8 pl-2 text-left text-sm ${selected ? SELECTED : ROW_UNSELECTED}`}
      >
        {db.name}
      </button>
      <RowMenu
        label={`Options for database: ${db.name}`}
        menuLabel={`Options for ${db.name}`}
        items={databaseItems(db, act, () => setDraft(db.name))}
        className="absolute right-1 opacity-0 group-hover:opacity-100 focus:opacity-100 [@media(hover:none)]:opacity-100"
      />
    </li>
  )
}

const SEARCH_CHATS_FROM = 9 // chats in a database before a search box appears above them
const RECENT_SHOWN = 3
const SEARCH_FROM = 9

// The databases in a box: the RECENT_SHOWN used last (the selected one always among them), and the
// rest behind "Show all", with a search box once there are many.
function DatabaseBox({ databases, database, act, onAdd, demo, loading }) {
  const [showAll, setShowAll] = useState(false)
  const [query, setQuery] = useState('')
  const recent = databases.slice(0, RECENT_SHOWN)
  const selected = databases.find((db) => db.id === database)
  const pinnedSelected = selected && !recent.includes(selected) ? [...recent.slice(0, -1), selected] : recent
  const needle = query.trim().toLowerCase()
  const shown = showAll
    ? databases.filter((db) => !needle || db.name.toLowerCase().includes(needle))
    : pinnedSelected
  const more = databases.length - RECENT_SHOWN
  return (
    <section
      aria-labelledby="databases-heading"
      className="flex max-h-[45%] shrink-0 flex-col rounded-xl border border-line bg-surface/40 p-1.5"
    >
      <div className="flex items-center justify-between pb-1 pl-2">
        <h2 id="databases-heading" className="text-sm font-medium">
          Databases
        </h2>
        {onAdd && (
          <button
            type="button"
            onClick={onAdd}
            aria-label="Add database"
            title="Add database"
            className="grid size-7 place-items-center rounded-md text-muted hover:bg-selected hover:text-fg"
          >
            <Icon name="plus" className="size-[18px]" />
          </button>
        )}
      </div>
      {showAll && databases.length >= SEARCH_FROM && (
        <label className="mx-0.5 mb-1 flex items-center gap-2 rounded-lg border border-line px-2 py-1 text-sm">
          <Icon name="search" className="size-3.5 text-faint" />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Find a database"
            aria-label="Find a database"
            className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-faint"
          />
        </label>
      )}
      {loading && (
        <Loading label="Loading databases">
          <Rows count={3} />
        </Loading>
      )}
      {!loading && (
        <ul className="qm-fade-in min-h-0 space-y-0.5 overflow-y-auto">
          {shown.map((db) => (
            <DatabaseRow key={db.id} db={db} selected={db.id === database} demo={demo} act={act} />
          ))}
          {showAll && shown.length === 0 && <li className="px-2 py-1.5 text-xs text-muted">No database matches.</li>}
        </ul>
      )}
      {more > 0 && (
        <button
          type="button"
          onClick={() => {
            setShowAll(!showAll)
            setQuery('')
          }}
          aria-expanded={showAll}
          className="mt-0.5 flex items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-xs text-muted hover:bg-selected/60 hover:text-fg"
        >
          {showAll ? 'Show less' : `Show all (${databases.length})`}
          <Icon name="chevron" className={`size-3.5 transition-transform ${showAll ? 'rotate-180' : ''}`} />
        </button>
      )}
    </section>
  )
}

// A chat's title, or an input in its place while it is being renamed.
function ChatRow({ chat, active, onOpen, onPin, onRename, onShare, onExport, onDelete }) {
  const [draft, setDraft] = useState(null) // the new title while renaming
  function save() {
    const title = draft?.trim()
    if (title && title !== chat.title) onRename(title)
    setDraft(null)
  }
  if (draft !== null) {
    return (
      <li>
        <input
          autoFocus
          value={draft}
          maxLength={300}
          aria-label="Chat title"
          onChange={(event) => setDraft(event.target.value)}
          onFocus={(event) => event.target.select()}
          onBlur={save}
          onKeyDown={(event) => {
            if (event.key === 'Enter') save()
            if (event.key === 'Escape') {
              event.stopPropagation()
              setDraft(null)
            }
          }}
          className="w-full rounded-lg border border-accent bg-surface px-2.5 py-1.5 text-sm outline-none"
        />
      </li>
    )
  }
  return (
    <li className="group relative flex items-center">
      <button
        type="button"
        onClick={onOpen}
        aria-current={active ? 'true' : undefined}
        title={chat.title}
        className={`min-w-0 flex-1 truncate rounded-lg py-1.5 pr-8 pl-2.5 text-left text-sm ${active ? SELECTED : ROW_UNSELECTED}`}
      >
        {chat.shared && (
          <span role="img" aria-label="Shared" title="Shared as a link" className="mr-1.5 inline-block align-[-1px] text-faint">
            <Icon name="link" className="size-3" />
          </span>
        )}
        {chat.title}
      </button>
      <ChatMenu
        chat={chat}
        onPin={onPin}
        onRename={() => setDraft(chat.title)}
        onShare={onShare}
        onExport={onExport}
        onDelete={onDelete}
        className="absolute right-1 opacity-0 group-hover:opacity-100 focus:opacity-100 [@media(hover:none)]:opacity-100"
      />
    </li>
  )
}

// Navigation, a drawer on phones: the databases (the selected one highlighted, + to add one), then
// the selected database's chats (pinned first, then by date), and the account menu at the bottom.
export default function Sidebar({
  open,
  onClose,
  databases,
  database,
  onSelectDatabase,
  onDatabaseAction = {},
  chats,
  activeChat,
  onOpenChat,
  onDeleteChat,
  onRenameChat,
  onPinChat,
  onExportChat = null,
  onShareChat = null,
  onNewChat,
  onAddDatabase,
  onSettings,
  onShortcuts = null,
  onSignOut = null,
  user = null,
  demo = false,
  version = null,
  databasesLoading = false,
  chatsLoading = false,
}) {
  const [deleting, setDeleting] = useState(null) // the chat waiting for confirmation
  const [deletingDb, setDeletingDb] = useState(null) // the database waiting for confirmation
  const act = { ...onDatabaseAction, select: onSelectDatabase, remove: (db) => setDeletingDb(db) }
  const [chatQuery, setChatQuery] = useState('')
  // A search belongs to its database: picking another one clears it.
  const [searchedIn, setSearchedIn] = useState(database)
  if (searchedIn !== database) {
    setSearchedIn(database)
    setChatQuery('')
  }
  const current = databases.find((db) => db.id === database)
  const own = chats.filter((chat) => chat.database === database)
  const needle = chatQuery.trim().toLowerCase()
  const groups = groupChatsByDate(needle ? own.filter((chat) => chat.title.toLowerCase().includes(needle)) : own)
  return (
    <>
      {open && <div aria-hidden="true" onClick={onClose} className="fixed inset-0 z-30 bg-black/30 md:hidden" />}
      <nav
        aria-label="Sidebar"
        className={`fixed inset-y-0 left-0 z-40 flex w-72 flex-col border-r border-line bg-sunken p-3 transition-transform md:static md:w-64 md:translate-x-0 ${
          open ? 'translate-x-0' : '-translate-x-full'
        }`}
      >
        <div className="mb-4 flex items-center justify-between px-1.5 pt-1">
          <span className="text-lg font-semibold tracking-tight">QueryMind</span>
          <button type="button" onClick={onClose} aria-label="Close menu" className="text-muted hover:text-fg md:hidden">
            <Icon name="close" />
          </button>
        </div>

        <DatabaseBox
          databases={databases}
          database={database}
          act={act}
          onAdd={onAddDatabase}
          demo={demo}
          loading={databasesLoading}
        />


        <button
          type="button"
          onClick={onNewChat}
          className="mt-3 flex items-center gap-2 rounded-lg px-2.5 py-2 text-sm hover:bg-selected/60"
        >
          <Icon name="plus" />
          New chat
          <kbd className="ml-auto hidden font-sans text-xs text-faint md:inline">{isMac ? '⌘K' : 'Ctrl K'}</kbd>
        </button>

        {own.length >= SEARCH_CHATS_FROM && (
          <label className="mt-2 flex items-center gap-2 rounded-lg border border-line bg-surface/60 px-2.5 py-1.5 text-sm">
            <Icon name="search" className="size-3.5 shrink-0 text-faint" />
            <input
              type="search"
              value={chatQuery}
              onChange={(event) => setChatQuery(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Escape' && chatQuery) {
                  event.stopPropagation()
                  setChatQuery('')
                }
              }}
              placeholder="Find a chat"
              aria-label="Find a chat"
              className="min-w-0 flex-1 bg-transparent outline-none placeholder:text-faint [&::-webkit-search-cancel-button]:hidden"
            />
          </label>
        )}

        <section aria-label="Chats" className="-mx-1 mt-2 min-h-0 flex-1 overflow-y-auto px-1">
          {needle && groups.length === 0 && (
            <p className="px-2.5 py-2 text-xs text-muted">No chats match “{chatQuery.trim()}”.</p>
          )}
          {chatsLoading && (
            <Loading label="Loading chats">
              <Rows count={6} />
            </Loading>
          )}
          {own.length === 0 && current && !chatsLoading && (
            <div className="mx-1 flex flex-col items-center gap-1.5 rounded-lg border border-dashed border-line px-3 py-5 text-center">
              <Icon name="chat" className="size-4 text-faint" />
              <p className="text-xs text-muted">No chats yet. Your questions about {current.name} will appear here.</p>
            </div>
          )}
          {groups.map((group) => (
            <section key={group.label} aria-label={group.label} className="qm-fade-in mb-3">
              <h3 className="px-2.5 pb-1 text-xs text-faint">{group.label}</h3>
              <ul className="space-y-0.5">
                {group.chats.map((chat) => (
                  <ChatRow
                    key={chat.id}
                    chat={chat}
                    active={chat.id === activeChat}
                    onOpen={() => onOpenChat(chat.id)}
                    onPin={() => onPinChat(chat.id, !chat.pinned)}
                    onRename={(title) => onRenameChat(chat.id, title)}
                    onExport={onExportChat ? (kind) => onExportChat(chat.id, kind) : null}
                    onShare={onShareChat ? () => onShareChat(chat) : null}
                    onDelete={() => setDeleting(chat)}
                  />
                ))}
              </ul>
            </section>
          ))}
        </section>

        <div className="border-t border-line pt-2">
          <AccountMenu user={user} onSettings={onSettings} onShortcuts={onShortcuts} onSignOut={onSignOut} version={version} />
        </div>
      </nav>

      <ConfirmDialog
        open={Boolean(deleting)}
        title="Delete chat?"
        action="Delete"
        onCancel={() => setDeleting(null)}
        onConfirm={() => {
          onDeleteChat(deleting.id)
          setDeleting(null)
        }}
      >
        <p>“{deleting?.title}” will be deleted for good.</p>
      </ConfirmDialog>

      <ConfirmDialog
        open={Boolean(deletingDb)}
        title="Delete database?"
        action="Delete"
        onCancel={() => setDeletingDb(null)}
        onConfirm={() => {
          onDatabaseAction.remove?.(deletingDb)
          setDeletingDb(null)
        }}
      >
        <p>“{deletingDb?.name}” will be deleted for good, with its chats and verified queries.</p>
      </ConfirmDialog>
    </>
  )
}
