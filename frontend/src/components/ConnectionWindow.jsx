import { useEffect, useState } from 'react'

import { getConnection, testSavedConnection, updateConnection } from '../api.js'
import ConnectForm, { ENGINES, toRequest } from './ConnectForm.jsx'
import { Bar, Loading } from './Shimmer.jsx'
import Window, { PRIMARY } from './Window.jsx'

// How to reach a connected database, in a window opened from its menu: change the details (the
// saved password stays unless a new one is typed), test them, save.
export default function ConnectionWindow({ database, onClose, onChanged }) {
  const [form, setForm] = useState(null)
  const [status, setStatus] = useState(null)
  const id = database.id

  useEffect(() => {
    getConnection(id)
      .then(({ has_password, ...details }) =>
        setForm({ ...details, port: String(details.port), password: '', savedPassword: has_password }),
      )
      .catch((error) => setStatus({ error: error.message }))
  }, [id])

  async function save(event) {
    event?.preventDefault()
    setStatus({ busy: true })
    try {
      const { savedPassword, ...details } = form
      const updated = await updateConnection(id, toRequest(details))
      setForm({ ...form, password: '', savedPassword: savedPassword || Boolean(form.password) })
      setStatus({ info: ['Connection saved.', ...updated.warnings] })
      onChanged()
    } catch (error) {
      setStatus({ error: error.message })
    }
  }

  const engine = ENGINES.find((e) => e.id === form?.engine)?.label
  return (
    <Window
      open
      onClose={onClose}
      title="Connection"
      closeLabel="Close connection"
      tabs={[{ id: 'connection', label: database.name, icon: 'database' }]}
      tab="connection"
      onTab={() => {}}
    >
      {() =>
        !form ? (
          status?.error ? (
            <p className="text-sm text-danger">{status.error}</p>
          ) : (
            <Loading label="Loading the connection" className="space-y-4">
              <Bar className="h-10 w-full rounded-lg" />
              <Bar className="h-48 w-full rounded-lg" />
            </Loading>
          )
        ) : (
          <div className="qm-fade-in space-y-4">
            <p className="truncate rounded-lg bg-sunken px-3 py-2.5 text-sm text-muted">
              {engine} · {form.host}/{form.database}
            </p>
            <form onSubmit={save}>
              <ConnectForm
                form={form}
                onChange={setForm}
                savedPassword={form.savedPassword}
                test={(details) => testSavedConnection(id, details)}
              >
                <div className="flex justify-end">
                  <button type="submit" disabled={Boolean(status?.busy)} className={PRIMARY}>
                    {status?.busy ? 'Saving…' : 'Save connection'}
                  </button>
                </div>
              </ConnectForm>
            </form>
            {status?.error && (
              <p role="alert" className="text-sm text-danger">
                {status.error}
              </p>
            )}
            {status?.info?.map((line) => (
              <p key={line} className="text-sm text-muted">
                {line}
              </p>
            ))}
          </div>
        )
      }
    </Window>
  )
}
