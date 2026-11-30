import { useEffect, useRef, useState } from 'react'

import { listModels } from '../api.js'
import { modelName as readableModel } from '../format.js'
import { THEMES } from '../theme.js'

const SIZES = [0, 1, 2, 3, 5, 8, 10, 15, 20]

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
          className={`flex-1 rounded-md px-2 py-1 capitalize disabled:opacity-40 ${
            value === option ? 'bg-sunken text-fg' : 'text-muted hover:text-fg'
          }`}
        >
          {option}
        </button>
      ))}
    </div>
  )
}

function Section({ title, children }) {
  return (
    <section className="space-y-2 border-t border-line pt-5 first:border-0 first:pt-0">
      <h3 className="text-sm font-medium">{title}</h3>
      {children}
    </section>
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
      className="space-y-3"
      onSubmit={(event) => {
        event.preventDefault()
        if (models && model) onSave({ provider, model, plan: planFor(info), key: key.trim() })
      }}
    >
      <label className="block space-y-1 text-sm">
        <span className="text-muted">Provider</span>
        <select
          value={provider}
          onChange={(event) => {
            setProvider(event.target.value)
            setModels(null)
            setStatus(null)
          }}
          className="w-full rounded-lg border border-line bg-surface px-3 py-2"
        >
          {providers.map((p) => (
            <option key={p.id} value={p.id}>
              {p.label}
              {p.free_tier ? ' (free tier)' : ''}
            </option>
          ))}
        </select>
      </label>
      {info && (
        <a href={info.key_url} target="_blank" rel="noreferrer" className="block text-xs text-accent hover:underline">
          Get {info.free_tier ? 'a free' : 'an'} {info.label} key
        </a>
      )}
      <label className="block space-y-1 text-sm">
        <span className="text-muted">API key</span>
        <div className="flex gap-2">
          <input
            type="password"
            autoComplete="off"
            spellCheck="false"
            value={key}
            onChange={(event) => {
              setKey(event.target.value)
              setModels(null)
              setStatus(null)
            }}
            className="min-w-0 flex-1 rounded-lg border border-line bg-surface px-3 py-2 font-mono"
          />
          <button
            type="button"
            onClick={check}
            disabled={!key.trim() || status?.busy}
            className="rounded-lg border border-line px-3 text-sm hover:border-faint disabled:opacity-40"
          >
            {status?.busy ? 'Checking…' : 'Check key'}
          </button>
        </div>
      </label>
      {status?.error && <p className="text-xs text-danger">{status.error}</p>}
      {models && models.length > 0 && (
        <>
          <label className="block space-y-1 text-sm">
            <span className="text-muted">Model</span>
            <select
              value={model}
              onChange={(event) => setModel(event.target.value)}
              className="w-full rounded-lg border border-line bg-surface px-3 py-2"
            >
              {models.map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
          </label>
          <div className="space-y-1 text-sm">
            <span className="text-muted">Plan</span>
            <Segmented
              label="Plan"
              options={['free', 'paid']}
              value={planFor(info)}
              onChange={setPlan}
              disabled={info?.free_tier ? [] : ['free']}
            />
          </div>
        </>
      )}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={!models || !model}
          className="rounded-lg bg-accent px-4 py-1.5 text-sm font-medium text-on-accent hover:bg-accent-hover disabled:bg-line disabled:text-faint"
        >
          Save
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} className="px-2 text-sm text-muted hover:text-fg">
            Cancel
          </button>
        )}
      </div>
    </form>
  )
}

export default function Settings({
  open,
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

  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      onClick={(event) => event.target === dialog.current && onClose()}
      aria-label="Settings"
      className="m-auto w-full max-w-md rounded-xl border border-line bg-surface p-0 text-fg backdrop:bg-black/40"
    >
      <div className="max-h-[85dvh] space-y-5 overflow-y-auto p-5">
        <div className="flex items-center justify-between">
          <h2 className="font-medium">Settings</h2>
          <button type="button" onClick={onClose} className="text-sm text-muted hover:text-fg">
            Done
          </button>
        </div>

        <Section title="Model and API key">
          {ownKey && !editingKey ? (
            <div className="space-y-2 text-sm">
              <p>
                Using your {provider?.label ?? ownKey.provider} key with <span className="font-mono">{ownKey.model}</span>{' '}
                <span className="text-muted">({ownKey.plan} plan)</span>
              </p>
              <div className="flex gap-3">
                <button type="button" onClick={() => setEditingKey(true)} className="text-accent hover:underline">
                  Change
                </button>
                <button type="button" onClick={() => onOwnKey(null)} className="text-muted hover:text-fg">
                  Remove key
                </button>
              </div>
            </div>
          ) : editingKey ? (
            <KeyForm
              providers={providers}
              current={ownKey}
              onSave={(settings) => {
                onOwnKey(settings)
                setEditingKey(false)
              }}
              onCancel={() => setEditingKey(false)}
            />
          ) : (
            <div className="space-y-2 text-sm">
              <p className="text-muted">
                {me?.demo
                  ? `You are using the free demo (${me.demo.remaining} of ${me.demo.limit} questions left today). Add your own key to ask without limits.`
                  : `Using the server's model, ${readableModel(health?.primary_model) || 'as configured'}.`}
              </p>
              <button type="button" onClick={() => setEditingKey(true)} className="text-accent hover:underline">
                {me?.demo ? 'Add your API key' : 'Use your own key instead'}
              </button>
            </div>
          )}
          <p className="text-xs text-muted">
            Your key stays in this browser. It is sent with your own questions and is never stored on the
            server.
          </p>
        </Section>

        <Section title="Conversation memory">
          <p className="text-sm text-muted">
            How many earlier questions QueryMind remembers, so follow-ups like "and in 2026?" make sense.
            Each one makes every request a little larger.
          </p>
          <label htmlFor="memory" className="sr-only">
            Conversation memory
          </label>
          <select
            id="memory"
            value={current}
            onChange={(event) => {
              const size = Number(event.target.value)
              onMemory(size === recommended ? null : size)
            }}
            className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm"
          >
            {sizes.map((size) => (
              <option key={size} value={size}>
                {label(size)}
              </option>
            ))}
          </select>
          {advice && (
            <p className="text-xs text-muted">
              Recommended for {modelName}
              {ownKey ? ` on a ${ownKey.plan} plan` : advice.plan ? ` on a ${advice.plan} plan` : ''}:{' '}
              {recommended}. {advice.reason}
            </p>
          )}
        </Section>

        <Section title="Theme">
          <Segmented label="Theme" options={THEMES} value={theme} onChange={onTheme} />
        </Section>

        {me?.auth_enabled && me.user && (
          <Section title="Account">
            <p className="text-sm">
              {me.user.name}
              {me.user.email && <span className="block text-muted">{me.user.email}</span>}
            </p>
            <div className="flex gap-4 text-sm">
              <button type="button" onClick={onSignOut} className="text-accent hover:underline">
                Sign out
              </button>
              <button
                type="button"
                onClick={() => {
                  if (window.confirm('Delete your account, chats and verified queries? This cannot be undone.')) {
                    onDeleteAccount()
                  }
                }}
                className="text-danger hover:underline"
              >
                Delete account
              </button>
              <a href="/privacy" target="_blank" rel="noreferrer" className="text-accent hover:underline">
                Privacy
              </a>
            </div>
          </Section>
        )}
      </div>
    </dialog>
  )
}
