import { useEffect, useState } from 'react'

import { forgetChoice, getAccount, listChoices, listModels } from '../api.js'
import { modelName as readableModel } from '../format.js'
import { THEMES } from '../theme.js'
import { Avatar } from './AccountButton.jsx'
import ConfirmDialog from './ConfirmDialog.jsx'
import Icon from './Icon.jsx'
import Window, { BUTTON, FIELD, Group, Note, PRIMARY, Row } from './Window.jsx'

const SIZES = [0, 1, 2, 3, 5, 8, 10, 15, 20]
const THEME_ICONS = { system: 'monitor', light: 'sun', dark: 'moon' }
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
            theme === option ? 'border-fg text-fg' : 'border-line text-muted hover:border-faint hover:text-fg'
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
        <Row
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
        </Row>
        <Row label="API key" htmlFor="key-value" description="Checking it lists the models it can use.">
          <div className="flex gap-2 sm:w-64">
            {/* A text field shown as dots, not a password field: browsers offer to save anything typed
                into a password field as a login, and ignore autocomplete="off" there. The data-
                attributes tell 1Password, LastPass and Bitwarden to leave it alone too. */}
            <input
              id="key-value"
              type="text"
              autoComplete="off"
              autoCorrect="off"
              autoCapitalize="off"
              spellCheck="false"
              data-1p-ignore=""
              data-lpignore="true"
              data-bwignore=""
              data-form-type="other"
              value={key}
              onChange={(event) => {
                setKey(event.target.value)
                setModels(null)
                setStatus(null)
              }}
              className={`${FIELD} min-w-0 flex-1 font-mono [-webkit-text-security:disc]`}
            />
            <button type="button" onClick={check} disabled={!key.trim() || status?.busy} className={BUTTON}>
              {status?.busy ? 'Checking…' : 'Check key'}
            </button>
          </div>
        </Row>
        {models && models.length > 0 && (
          <>
            <Row label="Model" htmlFor="key-model">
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
            </Row>
            <Row label="Plan" description="Free plans get a shorter conversation memory.">
              <div className="sm:w-64">
                <Segmented
                  label="Plan"
                  options={['free', 'paid']}
                  value={planFor(info)}
                  onChange={setPlan}
                  disabled={info?.free_tier ? [] : ['free']}
                />
              </div>
            </Row>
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
        <Row label="Theme" description="Light, dark, or the same as your device.">
          <ThemeCards theme={theme} onTheme={onTheme} />
        </Row>
      </Group>
      <Group title="Conversation">
        <Row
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
        </Row>
      </Group>
      {health?.version && <p className="text-xs text-faint">QueryMind {health.version}</p>}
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
      <Note>
        Your key stays in this browser. It is sent only with your own questions and is never stored on the
        server.
      </Note>
    </>
  )
}

// The chats shared as read-only links: copy a link again, or stop sharing (the link stops working).
function SharedTab({ chats, onCopy, onStop }) {
  const [copied, setCopied] = useState(null)
  async function copy(id) {
    try {
      await onCopy(id)
      setCopied(id)
      setTimeout(() => setCopied((shown) => (shown === id ? null : shown)), 1500)
    } catch {
      setCopied(null)
    }
  }
  return (
    <>
      <p className="mb-4 text-sm text-muted">
        Anyone signed in to QueryMind with a chat&apos;s link can read it, but not change it. Stop sharing to
        make its link stop working.
      </p>
      {chats.length === 0 ? (
        <p className="text-sm text-faint">No shared chats.</p>
      ) : (
        <ul aria-label="Shared chats" className="divide-y divide-line border-y border-line">
          {chats.map((chat) => (
            <li key={chat.id} className="flex items-center gap-3 py-3">
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm">{chat.title}</p>
                <p className="truncate text-xs text-muted">{chat.databaseName}</p>
              </div>
              <button type="button" onClick={() => copy(chat.id)} aria-label={`Copy link to ${chat.title}`} className={BUTTON}>
                {copied === chat.id ? 'Copied' : 'Copy link'}
              </button>
              <button
                type="button"
                onClick={() => onStop(chat.id)}
                aria-label={`Stop sharing ${chat.title}`}
                className="rounded-lg border border-danger/40 px-3 py-1.5 text-sm text-danger hover:bg-danger/10"
              >
                Stop sharing
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

// What you said ambiguous terms mean, per database, each with Forget. It loads when opened.
function ChoicesTab() {
  const [choices, setChoices] = useState(null) // null while loading
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let current = true
    listChoices()
      .then((found) => current && setChoices(found))
      .catch(() => current && setFailed(true))
    return () => {
      current = false
    }
  }, [])
  async function forget(id) {
    try {
      await forgetChoice(id)
      setChoices((list) => list.filter((c) => c.id !== id))
    } catch {
      setFailed(true)
    }
  }
  return (
    <>
      <p className="mb-4 text-sm text-muted">
        When QueryMind asks what a word such as &ldquo;revenue&rdquo; means, you can have it remember your answer for that
        database. Answers that use a saved choice say so in their receipt. Forget one to be asked again.
      </p>
      {failed && <p className="mb-3 text-sm text-danger">Saved choices could not be loaded or changed. Try again.</p>}
      {choices === null ? (
        !failed && <p className="text-sm text-faint">Loading…</p>
      ) : choices.length === 0 ? (
        <p className="text-sm text-faint">No saved choices.</p>
      ) : (
        <ul aria-label="Saved choices" className="divide-y divide-line border-y border-line">
          {choices.map((c) => (
            <li key={c.id} className="flex items-center gap-3 py-3">
              <div className="min-w-0 flex-1">
                <p className="text-sm [overflow-wrap:anywhere]">
                  &ldquo;{c.term}&rdquo; means {c.choice}
                </p>
                <p className="truncate text-xs text-muted">
                  {c.database_name}
                  {!c.applies && <span className="text-warn"> · no longer matches the definitions, so it is not used</span>}
                </p>
              </div>
              <button type="button" onClick={() => forget(c.id)} aria-label={`Forget what “${c.term}” means in ${c.database_name}`} className={BUTTON}>
                Forget
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

const VALUE = 'text-sm tabular-nums text-muted'
const longDate = (iso) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })

// Who is signed in, how and since when; how much of the limits they use; signing out and deleting
// the account. `demo` is today's free-question allowance as the app last counted it.
// What is kept and where, the full policy, and taking or deleting every chat.
function PrivacyTab({ signedIn, chatCount, onExport, onClear }) {
  const [confirming, setConfirming] = useState(false)
  const [exporting, setExporting] = useState(false)
  return (
    <>
      <Group title="Your data">
        <div className="space-y-2 py-4 text-sm text-muted">
          <p>
            QueryMind keeps {signedIn ? 'your account, ' : ''}your chats and the databases you add, so you can come back
            to them. Questions go to the model with the parts of your database needed to answer them.
          </p>
          <p>An API key of your own stays only in this browser; it is sent with each question and never stored.</p>
        </div>
        <Row label="Privacy policy" description="What is stored, what is sent where, and how to delete it.">
          <a href="/privacy" target="_blank" rel="noreferrer" className={`${BUTTON} inline-flex items-center gap-1.5`}>
            Read the privacy policy
          </a>
        </Row>
      </Group>
      <Group title="Your chats">
        <Row label="Export my data" description="Download every chat (questions, answers and queries) as one Markdown file.">
          <button
            type="button"
            disabled={exporting || chatCount === 0}
            onClick={async () => {
              setExporting(true)
              await onExport()
              setExporting(false)
            }}
            className={BUTTON}
          >
            {exporting ? 'Exporting…' : 'Export'}
          </button>
        </Row>
        <Row label="Clear all chats" description="Delete every chat for good; shared links stop working. Databases stay.">
          <button
            type="button"
            disabled={chatCount === 0}
            onClick={() => setConfirming(true)}
            className="rounded-lg border border-danger/40 px-3 py-1.5 text-sm text-danger hover:bg-danger/10 disabled:opacity-50"
          >
            Clear all chats
          </button>
        </Row>
      </Group>
      <ConfirmDialog
        open={confirming}
        title="Clear all chats?"
        action="Clear all chats"
        onCancel={() => setConfirming(false)}
        onConfirm={() => {
          setConfirming(false)
          onClear()
        }}
      >
        <p>
          All {chatCount} {chatCount === 1 ? 'chat' : 'chats'} will be deleted for good, and links to shared chats stop
          working. Your databases stay.
        </p>
      </ConfirmDialog>
    </>
  )
}

function AccountTab({ user, demo, onSignOut, onDeleteAccount }) {
  const [confirming, setConfirming] = useState(false)
  const [account, setAccount] = useState(null)
  useEffect(() => {
    let current = true
    getAccount()
      .then((details) => current && setAccount(details))
      .catch(() => {}) // the profile still shows; the details just stay away
    return () => {
      current = false
    }
  }, [])
  const allowance = demo ?? account?.demo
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
        {account?.sign_in_with?.length > 0 && (
          <Row label="Signed in with">
            <span className={VALUE}>{account.sign_in_with.join(', ')}</span>
          </Row>
        )}
        {account?.created_at && (
          <Row label="Member since">
            <span className={VALUE}>{longDate(account.created_at)}</span>
          </Row>
        )}
      </Group>
      {account && (
        <Group title="Usage & limits">
          <Row label="Databases" description="Databases you uploaded or connected.">
            <span className={VALUE}>
              {account.databases.used} of {account.databases.max}
            </span>
          </Row>
          <Row label="Storage" description="Space your uploaded databases take.">
            <span className={VALUE}>
              {account.storage.used_mb} of {account.storage.max_mb} MB
            </span>
          </Row>
          {allowance && (
            <Row label="Free questions today" description="Questions on the site's model; your own API key has no limit here.">
              <span className={VALUE}>
                {allowance.remaining} of {allowance.limit}
              </span>
            </Row>
          )}
        </Group>
      )}
      <Group title="Session">
        <Row label="Sign out" description="Sign out of QueryMind in this browser.">
          <button type="button" onClick={onSignOut} className={BUTTON}>
            Sign out
          </button>
        </Row>
      </Group>
      <Group title="Danger zone">
        <Row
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
        </Row>
      </Group>
      <ConfirmDialog
        open={confirming}
        title="Delete your account?"
        action="Delete my account"
        onCancel={() => setConfirming(false)}
        onConfirm={onDeleteAccount}
      >
        <p>This deletes, for good:</p>
        <ul className="list-disc space-y-0.5 pl-5">
          <li>your account and sign-in</li>
          <li>all your chats and verified queries</li>
          <li>every database you uploaded or connected</li>
        </ul>
        <p>It cannot be undone.</p>
      </ConfirmDialog>
    </>
  )
}

// Settings in a large window (see Window): General, Model & API key, Shared chats, Privacy and, when
// signed in, Account.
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
  sharedChats = [],
  onCopyShared,
  onStopSharing,
  onExportChats,
  onClearChats,
  chatCount = 0,
}) {
  const [editingKey, setEditingKey] = useState(false)
  useEffect(() => {
    if (!open) setEditingKey(false)
  }, [open])

  const user = me?.auth_enabled ? me.user : null
  const tabs = [
    { id: 'general', label: 'General', icon: 'gear' },
    { id: 'model', label: 'Model & API key', icon: 'key' },
    { id: 'shared', label: 'Shared chats', icon: 'share' },
    { id: 'choices', label: 'Saved choices', icon: 'bookmark' },
    { id: 'privacy', label: 'Privacy', icon: 'shield' },
    ...(user ? [{ id: 'account', label: 'Account', icon: 'user' }] : []),
  ]

  return (
    <Window open={open} onClose={onClose} title="Settings" closeLabel="Close settings" tabs={tabs} tab={tab} onTab={onTab}>
      {(active) => (
        <>
          {active === 'general' && (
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
          {active === 'model' && (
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
          {active === 'shared' && <SharedTab chats={sharedChats} onCopy={onCopyShared} onStop={onStopSharing} />}
          {active === 'choices' && <ChoicesTab />}
          {active === 'privacy' && (
            <PrivacyTab signedIn={Boolean(user)} chatCount={chatCount} onExport={onExportChats} onClear={onClearChats} />
          )}
          {active === 'account' && user && (
            <AccountTab user={user} demo={me?.demo} onSignOut={onSignOut} onDeleteAccount={onDeleteAccount} />
          )}
        </>
      )}
    </Window>
  )
}
