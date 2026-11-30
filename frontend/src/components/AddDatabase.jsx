import { useState } from 'react'

import { uploadDatabase } from '../api.js'
import Dialog, { DialogHeader } from './Dialog.jsx'

export const ACCEPT = '.sqlite,.sqlite3,.db,.csv,.tsv,.xlsx,.xlsm'

const size = (bytes) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / (1024 * 1024)).toFixed(1)} MB`

// Upload a SQLite file, or CSV/TSV/Excel files that become one table each.
export default function AddDatabase({ open, onClose, onAdded, limits }) {
  const [files, setFiles] = useState([])
  const [name, setName] = useState('')
  const [status, setStatus] = useState(null)
  const [dragging, setDragging] = useState(false)

  function close() {
    if (status?.busy) return
    setFiles([])
    setName('')
    setStatus(null)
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
      onAdded(record)
    } catch (error) {
      setStatus({ error: error.message })
    }
  }

  const choose = (list) => {
    setFiles([...list])
    setStatus(null)
  }

  return (
    <Dialog open={open} onClose={close} label="Add a database">
      <DialogHeader title="Add a database" onClose={close} action="Cancel" />
      <form className="space-y-4" onSubmit={submit}>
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
          className={`block cursor-pointer rounded-lg border border-dashed px-4 py-6 text-center text-sm ${
            dragging ? 'border-accent bg-sunken' : 'border-line hover:border-faint'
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
              <span className="block">Drop files here or choose them</span>
              <span className="mt-1 block text-xs text-muted">
                A SQLite database, or CSV and Excel files (each becomes a table)
                {limits ? `, up to ${limits.max_upload_mb} MB` : ''}
              </span>
            </>
          ) : (
            <ul className="space-y-1 text-left">
              {files.map((file) => (
                <li key={file.name} className="flex justify-between gap-3">
                  <span className="truncate">{file.name}</span>
                  <span className="shrink-0 text-faint">{size(file.size)}</span>
                </li>
              ))}
            </ul>
          )}
        </label>
        <label className="block space-y-1 text-sm">
          <span className="text-muted">Name (optional)</span>
          <input
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={files[0]?.name.replace(/\.[^.]+$/, '') ?? 'Named after the first file'}
            maxLength={100}
            className="w-full rounded-lg border border-line bg-surface px-3 py-2"
          />
        </label>
        {status?.error && (
          <p role="alert" className="text-sm text-danger">
            {status.error}
          </p>
        )}
        <p className="text-xs text-muted">
          Only you can see databases you add. Questions about them always run read-only.
        </p>
        <button
          type="submit"
          disabled={files.length === 0 || status?.busy}
          className="rounded-lg bg-accent px-4 py-1.5 text-sm font-medium text-on-accent hover:bg-accent-hover disabled:bg-line disabled:text-faint"
        >
          {status?.busy ? 'Uploading…' : 'Upload'}
        </button>
      </form>
    </Dialog>
  )
}
