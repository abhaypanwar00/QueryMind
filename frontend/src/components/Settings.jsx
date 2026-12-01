import { useEffect, useRef, useState } from 'react'

import { listModels } from '../api.js'
import { modelName as readableModel } from '../format.js'
import { THEMES } from '../theme.js'
import { Avatar } from './AccountMenu.jsx'
import Dialog from './Dialog.jsx'
import Icon from './Icon.jsx'

const SIZES = [0, 1, 2, 3, 5, 8, 10, 15, 20]
const THEME_ICONS = { system: 'monitor', light: 'sun', dark: 'moon' }
const BUTTON = 'rounded-lg border border-line px-3 py-1.5 text-sm hover:border-faint disabled:opacity-40'
const PRIMARY =
  'rounded-lg bg-accent px-4 py-1.5 text-sm font-medium text-on-accent hover:bg-accent-hover disabled:bg-line disabled:text-faint'
const FIELD = 'w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm'

function Segmented({ label, options, value, onChange, disabled = [] }) {
  return (
    <div role="radiogroup" aria-label={label} className="flex rounded-lg border border-line p-0.5 text-sm">
      {options.map((option) => (
        <button
          key={option}
          type="button"
          role="radio"
          aria-checked={value === option}
          disabled={disabled.includes(option)}
          onClick={() => onChange(option)}
          className={`flex-1 rounded-md px-3 py-1 capitalize disabled:opacity-40 ${
            value === option ? 'bg-sunken text-fg' : 'text-muted hover:text-fg'
          }`}
        >
          {option}
        </button>
      ))}
    </div>
  )
}

// A group of settings under a small heading.
function Group({ title, children }) {
  return (
    <section className="mb-8 last:mb-0">
      <h3 className="mb-1 text-sm font-medium">{title}</h3>
      <div className="divide-y divide-line border-y border-line">{children}</div>
    </section>
  )
}

// One setting: what it is on the left, its control on the right (stacked on narrow screens).
function SettingRow({ label, description, children, htmlFor }) {
  const Label = htmlFor ? 'label' : 'p'
  return (
    <div className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center sm:justify-between sm:gap-8">
      <div className="min-w-0 max-w-md">
        <Label htmlFor={htmlFor} className="block text-sm">
          {label}
        </Label>
        {description && <p className="mt-0.5 text-xs text-muted">{description}</p>}
      </div>
      <div className="shrink-0">{children}</div>
    </div>
  )
}

function ThemeCards({ theme, onTheme }) {
  return (
    <div role="radiogroup" aria-label="Theme" className="flex gap-2">
      {THEMES.map((option) => (
        <button
          key={option}
          type="button"
          role="radio"
          aria-checked={theme === option}
          onClick={() => onTheme(option)}
          className={`flex w-20 flex-col items-center gap-1.5 rounded-lg border px-2 py-2.5 text-xs capitalize ${
            theme === option ? 'border-accent text-fg' : 'border-line text-muted hover:border-faint hover:text-fg'
          }`}
        >
          <Icon name={THEME_ICONS[option]} className="size-5" />
          {option}
        </button>
      ))}
    </div>
  )
}

// Choose a provider, paste a key, check it (which loads the models it can use), then save.
function KeyForm({ providers, current, onSave, onCancel }) {
  const [provider, setProvider] = useState(current?.provider ?? providers[0]?.id ?? '')
  const [key, setKey] = useState('')
  const [models, setModels] = useState(null)
  const [model, setModel] = useState('')
  const [plan, setPlan] = useState(current?.plan ?? 'free')
  const [status, setStatus] = useState(null)
  const info = providers.find((p) => p.id === provider)
  const planFor = (p) => (p?.free_tier ? plan : 'paid')

  async function check() {
    setStatus({ busy: true })
    setModels(null)
    try {
      const found = await listModels(provider, key.trim())
      setModels(found.models)
      setModel(found.suggested ?? found.models[0] ?? '')
      setStatus(found.models.length ? { ok: true } : { error: 'This key has no text models.' })
    } catch (error) {
      setStatus({ error: error.message })
    }
  }

  return (
    <form
      className="rounded-lg border border-line px-4"
      onSubmit={(event) => {
        event.preventDefault()
        if (models && model) onSave({ provider, model, plan: planFor(info), key: key.trim() })
      }}
    >
      <div className="divide-y divide-line">
        <SettingRow
          label="Provider"
          htmlFor="key-provider"
          description={
            info && (
              <a href={info.key_url} target="_blank" rel="noreferrer" className="text-accent hover:underline">
                Get {info.free_tier ? 'a free' : 'an'} {info.label} key
              </a>
            )
          }
        >
          <select
            id="key-provider"
            value={provider}
            onChange={(event) => {
              setProvider(event.target.value)
              setModels(null)
              setStatus(null)
            }}
            className={`${FIELD} sm:w-64`}
          >
            {providers.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
                {p.free_tier ? ' (free tier)' : ''}
              </option>
            ))}
          </select>
        </SettingRow>
        <SettingRow label="API key" htmlFor="key-value" description="Checking it lists the models it can use.">
          <div className="flex gap-2 sm:w-64">
            <input
              id="key-value"
              type="password"
              autoComplete="off"
              spellCheck="false"
              value={key}
              onChange={(event) => {
                setKey(event.target.value)
                setModels(null)
                setStatus(null)
              }}
              className={`${FIELD} min-w-0 flex-1 font-mono`}
            />
            <button type="button" onClick={check} disabled={!key.trim() || status?.busy} className={BUTTON}>
              {status?.busy ? 'Checking…' : 'Check key'}
            </button>
          </div>
        </SettingRow>
        {models && models.length > 0 && (
          <>
            <SettingRow label="Model" htmlFor="key-model">
              <select
                id="key-model"
                value={model}
                onChange={(event) => setModel(event.target.value)}
                className={`${FIELD} sm:w-64`}
              >
                {models.map((m) => (
                  <option key={m}>{m}</option>
                ))}
              </select>
            </SettingRow>
            <SettingRow label="Plan" description="Free plans get a shorter conversation memory.">
              <div className="sm:w-64">
                <Segmented
                  label="Plan"
                  options={['free', 'paid']}
                  value={planFor(info)}
                  onChange={setPlan}
                  disabled={info?.free_tier ? [] : ['free']}
                />
              </div>
            </SettingRow>
          </>
        )}
      </div>
      {status?.error && <p className="pb-2 text-xs text-danger">{status.error}</p>}
      <div className="flex justify-end gap-2 border-t border-line py-3">
        {onCancel && (
          <button type="button" onClick={onCancel} className={BUTTON}>
            Cancel
          </button>
        )}
        <button type="submit" disabled={!models || !model} className={PRIMARY}>
          Save
        </button>
      </div>
    </form>
  )
}

function GeneralTab({ theme, onTheme, memory, onMemory, health, providers, ownKey }) {
  const provider = providers.find((p) => p.id === ownKey?.provider)
  const advice = ownKey && provider ? provider.memory[ownKey.plan] : health?.memory
  const recommended = advice?.turns ?? advice?.recommended ?? health?.memory?.default ?? 5
  const current = memory ?? recommended
  const sizes = [...new Set([...SIZES, recommended])].sort((a, b) => a - b)
  const label = (size) =>
    `${size === 0 ? 'Off' : `Last ${size} question${size === 1 ? '' : 's'}`}${size === recommended ? ' (recommended)' : ''}`
  const modelName = ownKey
    ? `${provider?.label ?? ownKey.provider} · ${ownKey.model}`
    : readableModel(health?.primary_model)
  const plan = ownKey ? ownKey.plan : advice?.plan
  return (
    <>
      <Group title="Appearance">
        <SettingRow label="Theme" description="Light, dark, or the same as your device.">
          <ThemeCards theme={theme} onTheme={onTheme} />
        </SettingRow>
      </Group>
      <Group title="Conversation">
        <SettingRow
          label="Conversation memory"
          htmlFor="memory"
          description={
            <>
              How many earlier questions QueryMind remembers, so follow-ups like “and in 2026?” make sense.
              {advice && (
                <span className="mt-1 block">
                  Recommended for {modelName}
                  {plan ? ` on a ${plan} plan` : ''}: {recommended}. {advice.reason}
                </span>
              )}
            </>
          }
        >
          <select
            id="memory"
            value={current}
            onChange={(event) => {
              const size = Number(event.target.value)
              onMemory(size === recommended ? null : size)
            }}
            className={`${FIELD} sm:w-64`}
          >
            {sizes.map((size) => (
              <option key={size} value={size}>
                {label(size)}
              </option>
            ))}
          </select>
        </SettingRow>
      </Group>
    </>
  )
}

function ModelTab({ health, me, providers, ownKey, onOwnKey, editing, setEditing }) {
  const provider = providers.find((p) => p.id === ownKey?.provider)
  const name = ownKey
    ? readableModel(`${ownKey.provider}:${ownKey.model}`) || ownKey.model
    : readableModel(health?.primary_model) || 'The server’s model'
  const source = ownKey
    ? `Your ${provider?.label ?? ownKey.provider} key · ${ownKey.plan} plan`
    : me?.demo
      ? `Free demo · ${me.demo.remaining} of ${me.demo.limit} questions left today`
      : 'The server’s model'
  return (
    <>
      <Group title="Current model">
        <div className="flex flex-col gap-3 py-4 sm:flex-row sm:items-center">
          <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-sunken text-muted">
            <Icon name="key" className="size-5" />
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-sm font-medium">{name}</p>
            <p className="text-xs text-muted">{source}</p>
          </div>
          {!editing && (
            <div className="flex gap-2">
              {ownKey ? (
                <>
                  <button type="button" onClick={() => setEditing(true)} className={BUTTON}>
                    Change
                  </button>
                  <button type="button" onClick={() => onOwnKey(null)} className={BUTTON}>
                    Remove key
                  </button>
                </>
              ) : (
                <button type="button" onClick={() => setEditing(true)} className={BUTTON}>
                  {me?.demo ? 'Add your API key' : 'Use your own key instead'}
                </button>
              )}
            </div>
          )}
        </div>
      </Group>
      {editing && (
        <section className="mb-8">
          <h3 className="mb-2 text-sm font-medium">{ownKey ? 'Change your key' : 'Use your own key'}</h3>
          <KeyForm
            providers={providers}
            current={ownKey}
            onSave={(settings) => {
              onOwnKey(settings)
              setEditing(false)
            }}
            onCancel={() => setEditing(false)}
          />
        </section>
      )}
      <p className="flex gap-2 rounded-lg bg-sunken px-3 py-2.5 text-xs text-muted">
        <Icon name="info" className="size-4 shrink-0" />
        Your key stays in this browser. It is sent only with your own questions and is never stored on the
        server.
      </p>
    </>
  )
}

function AccountTab({ user, onSignOut, onDeleteAccount }) {
  const [confirming, setConfirming] = useState(false)
  return (
    <>
      <Group title="Profile">
        <div className="flex items-center gap-3 py-4">
          <Avatar name={user.name || user.email} className="size-10 text-sm" />
          <div className="min-w-0">
            <p className="truncate text-sm font-medium">{user.name || user.email}</p>
            {user.email && <p className="truncate text-xs text-muted">{user.email}</p>}
          </div>
        </div>
        <SettingRow label="Sign out" description="Sign out of QueryMind in this browser.">
          <button type="button" onClick={onSignOut} className={BUTTON}>
            Sign out
          </button>
        </SettingRow>
      </Group>
      <Group title="Danger zone">
        <SettingRow
          label="Delete account"
          description="Permanently delete your account, chats, verified queries and every database you added."
        >
          <button
            type="button"
            onClick={() => setConfirming(true)}
            className="rounded-lg border border-danger/40 px-3 py-1.5 text-sm text-danger hover:bg-danger/10"
          >
            Delete account
          </button>
        </SettingRow>
      </Group>
      <Dialog open={confirming} onClose={() => setConfirming(false)} label="Delete your account?">
        <h2 className="font-medium">Delete your account?</h2>
        <div className="space-y-2 text-sm text-muted">
          <p>This deletes, for good:</p>
          <ul className="list-disc space-y-0.5 pl-5">
            <li>your account and sign-in</li>
            <li>all your chats and verified queries</li>
            <li>every database you uploaded or connected</li>
          </ul>
          <p>It cannot be undone.</p>
        </div>
        <div className="flex justify-end gap-2">
          <button type="button" onClick={() => setConfirming(false)} className={BUTTON}>
            Cancel
          </button>
          <button
            type="button"
            onClick={onDeleteAccount}
            className="rounded-lg bg-danger px-4 py-1.5 text-sm font-medium text-white hover:opacity-90"
          >
            Delete my account
          </button>
        </div>
      </Dialog>
    </>
  )
}

// Settings in a large window: tabs on the left (a row on phones), the chosen tab on the right.
export default function Settings({
  open,
  tab = 'general',
  onTab,
  onClose,
  theme,
  onTheme,
  memory,
  onMemory,
  health,
  me,
  providers,
  ownKey,
  onOwnKey,
  onSignOut,
  onDeleteAccount,
}) {
  const dialog = useRef(null)
  const [editingKey, setEditingKey] = useState(false)
  useEffect(() => {
    const box = dialog.current
    if (!box) return
    if (open && !box.open) box.showModal?.()
    if (!open && box.open) box.close?.()
    if (!open) setEditingKey(false)
  }, [open])

  const user = me?.auth_enabled ? me.user : null
  const tabs = [
    { id: 'general', label: 'General', icon: 'gear' },
    { id: 'model', label: 'Model & API key', icon: 'key' },
    ...(user ? [{ id: 'account', label: 'Account', icon: 'user' }] : []),
  ]
  const active = tabs.find((t) => t.id === tab) ?? tabs[0]

  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && onClose()}
      aria-label="Settings"
      className="m-auto h-dvh max-h-none w-full max-w-none border-line bg-surface p-0 text-fg backdrop:bg-black/50 md:h-[min(600px,90dvh)] md:w-[min(56rem,calc(100%-2rem))] md:rounded-xl md:border"
    >
      {open && (
        <div className="flex h-full flex-col md:flex-row">
          <div className="shrink-0 border-b border-line bg-sunken md:w-56 md:border-r md:border-b-0">
            <h2 className="px-5 pt-4 pb-2 text-lg font-semibold tracking-tight md:pt-5 md:pb-4">Settings</h2>
            <div
              role="tablist"
              aria-label="Settings sections"
              aria-orientation="vertical"
              className="flex gap-1 overflow-x-auto px-3 pb-2 md:flex-col md:px-2"
            >
              {tabs.map((t) => (
                <button
                  key={t.id}
                  type="button"
                  role="tab"
                  id={`settings-tab-${t.id}`}
                  aria-selected={t.id === active.id}
                  aria-controls="settings-panel"
                  onClick={() => onTab?.(t.id)}
                  className={`flex shrink-0 items-center gap-2.5 rounded-lg px-3 py-2 text-left text-sm ${
                    t.id === active.id ? 'bg-selected font-medium text-fg' : 'text-muted hover:bg-selected/60 hover:text-fg'
                  }`}
                >
                  <Icon name={t.icon} className="size-4" />
                  {t.label}
                </button>
              ))}
            </div>
          </div>

          <div className="flex min-h-0 min-w-0 flex-1 flex-col">
            <div className="flex items-center justify-between px-6 pt-5 pb-3">
              <h2 className="text-base font-medium">{active.label}</h2>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close settings"
                className="rounded-md p-1 text-muted hover:bg-sunken hover:text-fg"
              >
                <Icon name="close" className="size-5" />
              </button>
            </div>
            <div
              id="settings-panel"
              role="tabpanel"
              aria-labelledby={`settings-tab-${active.id}`}
              className="min-h-0 flex-1 overflow-y-auto px-6 pb-6"
            >
              {active.id === 'general' && (
                <GeneralTab
                  theme={theme}
                  onTheme={onTheme}
                  memory={memory}
                  onMemory={onMemory}
                  health={health}
                  providers={providers}
                  ownKey={ownKey}
                />
              )}
              {active.id === 'model' && (
                <ModelTab
                  health={health}
                  me={me}
                  providers={providers}
                  ownKey={ownKey}
                  onOwnKey={onOwnKey}
                  editing={editingKey}
                  setEditing={setEditingKey}
                />
              )}
              {active.id === 'account' && user && (
                <AccountTab user={user} onSignOut={onSignOut} onDeleteAccount={onDeleteAccount} />
              )}
            </div>
          </div>
        </div>
      )}
    </dialog>
  )
}
