import Icon from './Icon.jsx'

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

// The account row at the bottom of the sidebar: who is signed in, and a gear. It opens Settings.
export default function AccountButton({ user, onSettings }) {
  const name = user?.name || user?.email || 'Local user'
  return (
    <button
      type="button"
      onClick={onSettings}
      aria-label="Settings"
      title="Settings"
      className="flex w-full items-center gap-2.5 rounded-lg px-2 py-2 text-left hover:bg-selected"
    >
      <Avatar name={name} />
      <span className="min-w-0 flex-1 truncate text-sm font-medium">{name}</span>
      <Icon name="gear" className="size-4 shrink-0 text-faint" />
    </button>
  )
}
