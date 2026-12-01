import { useState } from 'react'

import { connectDatabase, uploadDatabase } from '../api.js'
import ConnectForm, { emptyConnection, toRequest } from './ConnectForm.jsx'
import Icon from './Icon.jsx'
import Window, { BUTTON, FIELD, Group, Note, PRIMARY, Row } from './Window.jsx'

export const ACCEPT = '.sqlite,.sqlite3,.db,.csv,.tsv,.xlsx,.xlsm'

const size = (bytes) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`

const TABS = [
  { id: 'upload', label: 'Upload files', icon: 'upload' },
  { id: 'connect', label: 'Connect a database', icon: 'database' },
]

const NAME_HELP = 'Optional. Shown in the sidebar; you can rename it later.'

// Connect a live MySQL or PostgreSQL database.
function Connect({ onAdded, onCancel }) {
  const [form, setForm] = useState(emptyConnection)
  const [name, setName] = useState('')
  const [status, setStatus] = useState(null)

  async function submit(event) {
    event.preventDefault()
    setStatus({ busy: true })
    try {
      const record = await connectDatabase({ ...toRequest(form), name: name.trim() })
      setForm(emptyConnection())
      setName('')
      setStatus(null)
      onAdded(record)
    } catch (error) {
      setStatus({ error: error.message })
    }
  }

  const ready = form.host.trim() && form.database.trim() && form.username.trim()
  return (
    <form onSubmit={submit}>
      <p className="mb-4 text-sm text-muted">
        A MySQL or PostgreSQL server you can reach from here. Questions only ever read from it.
      </p>
      <ConnectForm form={form} onChange={setForm}>
        <Group>
          <Row label="Name" htmlFor="connect-name" description={NAME_HELP}>
            <input
              id="connect-name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder={form.database || 'Named after the database'}
              maxLength={100}
              className={`${FIELD} sm:w-64`}
            />
          </Row>
        </Group>
        {status?.error && (
          <p role="alert" className="text-sm text-danger">
            {status.error}
          </p>
        )}
        <div className="flex justify-end gap-2 pt-1">
          <button type="button" onClick={onCancel} className={BUTTON}>
            Cancel
          </button>
          <button type="submit" disabled={!ready || status?.busy} className={PRIMARY}>
            {status?.busy ? 'Connecting…' : 'Connect'}
          </button>
        </div>
      </ConnectForm>
    </form>
  )
}

// Add a database in a window like Settings: upload a SQLite file or CSV/Excel files, or connect a
// live server.
export default function AddDatabase({ open, onClose, onAdded, limits }) {
  const [tab, setTab] = useState('upload')
  const [files, setFiles] = useState([])
  const [name, setName] = useState('')
  const [status, setStatus] = useState(null)
  const [dragging, setDragging] = useState(false)

  function close() {
    if (status?.busy) return
    setFiles([])
    setName('')
    setStatus(null)
    setTab('upload')
    onClose()
  }

  async function submit(event) {
    event.preventDefault()
    setStatus({ busy: true })
    try {
      const record = await uploadDatabase(files, name.trim())
      setFiles([])
      setName('')
      setStatus(null)
      onAdded(record, { named: Boolean(name.trim()) })
    } catch (error) {
      setStatus({ error: error.message })
    }
  }

  const choose = (list) => {
    setFiles([...list])
    setStatus(null)
  }

  return (
    <Window
      open={open}
      onClose={close}
      title="Add a database"
      closeLabel="Close add a database"
      tabs={TABS}
      tab={tab}
      onTab={setTab}
    >
      {(active) =>
        active === 'connect' ? (
          <Connect onAdded={onAdded} onCancel={close} />
        ) : (
          <form className="space-y-6" onSubmit={submit}>
            <label
              onDragOver={(event) => {
                event.preventDefault()
                setDragging(true)
              }}
              onDragLeave={() => setDragging(false)}
              onDrop={(event) => {
                event.preventDefault()
                setDragging(false)
                choose(event.dataTransfer.files)
              }}
              className={`flex min-h-40 cursor-pointer flex-col items-center justify-center rounded-xl border border-dashed px-4 py-8 text-center text-sm ${
                dragging ? 'border-accent bg-sunken' : 'border-line hover:border-faint hover:bg-sunken/60'
              }`}
            >
              <input
                type="file"
                multiple
                accept={ACCEPT}
                aria-label="Files"
                className="sr-only"
                onChange={(event) => choose(event.target.files)}
              />
              {files.length === 0 ? (
                <>
                  <Icon name="upload" className="mb-2 size-6 text-muted" />
                  <span className="block">Drop files here or click to choose them</span>
                  <span className="mt-1 block text-xs text-muted">
                    A SQLite database, or CSV and Excel files (each becomes a table)
                    {limits ? `, up to ${limits.max_upload_mb} MB` : ''}
                  </span>
                </>
              ) : (
                <ul className="w-full max-w-md space-y-1 text-left">
                  {files.map((file) => (
                    <li key={file.name} className="flex justify-between gap-3">
                      <span className="truncate">{file.name}</span>
                      <span className="shrink-0 text-faint">{size(file.size)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </label>
            <Group>
              <Row label="Name" htmlFor="upload-name" description={NAME_HELP}>
                <input
                  id="upload-name"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder={files[0]?.name.replace(/\.[^.]+$/, '') ?? 'Named after the first file'}
                  maxLength={100}
                  className={`${FIELD} sm:w-64`}
                />
              </Row>
            </Group>
            {status?.error && (
              <p role="alert" className="text-sm text-danger">
                {status.error}
              </p>
            )}
            <Note>Only you can see databases you add. Questions about them always run read-only.</Note>
            <div className="flex justify-end gap-2">
              <button type="button" onClick={close} className={BUTTON}>
                Cancel
              </button>
              <button type="submit" disabled={files.length === 0 || status?.busy} className={PRIMARY}>
                {status?.busy ? 'Uploading…' : 'Upload'}
              </button>
            </div>
          </form>
        )
      }
    </Window>
  )
}
