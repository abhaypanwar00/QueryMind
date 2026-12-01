import { useState } from 'react'

import { testConnection } from '../api.js'

export const ENGINES = [
  { id: 'mysql', label: 'MySQL', port: 3306 },
  { id: 'postgres', label: 'PostgreSQL', port: 5432 },
]
const SSL = [
  { id: 'require', label: 'Encrypted' },
  { id: 'verify', label: 'Encrypted, verify certificate' },
  { id: 'disable', label: 'Not encrypted' },
]
const field = 'w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm'

export const emptyConnection = () => ({
  engine: 'mysql',
  host: '',
  port: '',
  database: '',
  username: '',
  password: '',
  schema: '',
  ssl: 'require',
})

// What the API expects: a number or nothing for the port.
export const toRequest = (form) => ({ ...form, port: form.port ? Number(form.port) : null })

function Field({ label, children, className = '' }) {
  return (
    <label className={`block space-y-1 text-sm ${className}`}>
      <span className="text-muted">{label}</span>
      {children}
    </label>
  )
}

// Host, database, user and password for a MySQL or PostgreSQL database, with a "Test" button.
// `children` (the name field, buttons) render at the end; `savedPassword` means an empty password
// keeps the one already saved, and `test` checks the details (by default as a new connection).
export default function ConnectForm({ form, onChange, savedPassword = false, test = testConnection, children }) {
  const [check, setCheck] = useState(null)
  const engine = ENGINES.find((e) => e.id === form.engine)
  const set = (key) => (event) => {
    onChange({ ...form, [key]: event.target.value })
    setCheck(null)
  }

  async function runTest() {
    setCheck({ busy: true })
    try {
      const { savedPassword: _, ...details } = form
      setCheck({ result: await test(toRequest(details)) })
    } catch (error) {
      setCheck({ error: error.message })
    }
  }

  const ready = form.host.trim() && form.database.trim() && form.username.trim()
  return (
    <div className="space-y-3">
      <div role="radiogroup" aria-label="Engine" className="flex rounded-lg border border-line p-0.5 text-sm">
        {ENGINES.map((option) => (
          <button
            key={option.id}
            type="button"
            role="radio"
            aria-checked={form.engine === option.id}
            onClick={() => {
              onChange({ ...form, engine: option.id })
              setCheck(null)
            }}
            className={`flex-1 rounded-md px-2 py-1 ${
              form.engine === option.id ? 'bg-selected text-fg' : 'text-muted hover:text-fg'
            }`}
          >
            {option.label}
          </button>
        ))}
      </div>
      <div className="flex gap-3">
        <Field label="Host" className="flex-1">
          <input value={form.host} onChange={set('host')} placeholder="db.example.com" autoComplete="off" className={field} />
        </Field>
        <Field label="Port" className="w-24">
          <input value={form.port} onChange={set('port')} placeholder={String(engine.port)} inputMode="numeric" className={field} />
        </Field>
      </div>
      <div className="flex gap-3">
        <Field label="Database" className="flex-1">
          <input value={form.database} onChange={set('database')} autoComplete="off" className={field} />
        </Field>
        {form.engine === 'postgres' && (
          <Field label="Schema" className="w-36">
            <input value={form.schema} onChange={set('schema')} placeholder="public" autoComplete="off" className={field} />
          </Field>
        )}
      </div>
      <div className="flex gap-3">
        <Field label="User" className="flex-1">
          <input value={form.username} onChange={set('username')} autoComplete="off" className={field} />
        </Field>
        <Field label="Password" className="flex-1">
          <input
            type="password"
            value={form.password}
            onChange={set('password')}
            placeholder={savedPassword ? 'Unchanged' : ''}
            autoComplete="new-password"
            className={field}
          />
        </Field>
      </div>
      <Field label="Connection">
        <select value={form.ssl} onChange={set('ssl')} className={field}>
          {SSL.map((option) => (
            <option key={option.id} value={option.id}>
              {option.label}
            </option>
          ))}
        </select>
      </Field>
      <p className="text-xs text-muted">
        QueryMind only reads. For extra safety, connect as a user that can only read.
      </p>
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          onClick={runTest}
          disabled={!ready || check?.busy}
          className="rounded-lg border border-line px-3 py-1.5 text-sm hover:border-faint disabled:opacity-40"
        >
          {check?.busy ? 'Testing…' : 'Test connection'}
        </button>
        {check?.result && (
          <span role="status" className="text-sm text-muted">
            Connected to {engine.label} {check.result.version} · {check.result.tables}{' '}
            {check.result.tables === 1 ? 'table' : 'tables'}
          </span>
        )}
      </div>
      {check?.error && (
        <p role="alert" className="text-sm text-danger">
          {check.error}
        </p>
      )}
      {check?.result?.warnings.map((warning) => (
        <p key={warning} className="text-sm text-muted">
          {warning}
        </p>
      ))}
      {children}
    </div>
  )
}
