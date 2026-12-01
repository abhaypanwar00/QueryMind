import { useEffect, useState } from 'react'

import { shareChat, unshareChat } from '../api.js'
import { copyText } from '../clipboard.js'
import Dialog from './Dialog.jsx'

// "Share chat": makes (or shows) the chat's read-only link, copies it, or stops sharing it.
// `onShared(true|false)` tells the chat list whether the chat is shared now.
export default function ShareDialog({ chat, onClose, onShared }) {
  const [link, setLink] = useState(null)
  const [error, setError] = useState(null)
  const [copied, setCopied] = useState(false)
  const id = chat?.id

  useEffect(() => {
    if (!id) return
    setLink(null)
    setError(null)
    setCopied(false)
    shareChat(id)
      .then(({ url }) => {
        setLink(`${window.location.origin}${url}`)
        onShared(id, true)
      })
      .catch((problem) => setError(problem.message))
    // A new link only when another chat is shared.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id])

  async function copy() {
    try {
      await copyText(link)
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }

  async function stop() {
    try {
      await unshareChat(id)
      onShared(id, false)
      onClose()
    } catch (problem) {
      setError(problem.message)
    }
  }

  return (
    <Dialog open={Boolean(chat)} onClose={onClose} label="Share chat">
      <h2 className="font-medium">Share chat</h2>
      <p className="text-sm text-muted">
        Anyone signed in to QueryMind with this link can see this chat&apos;s questions and results. They cannot
        change it.
      </p>
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : (
        <div className="flex gap-2">
          <label htmlFor="share-link" className="sr-only">
            Link
          </label>
          <input
            id="share-link"
            readOnly
            value={link ?? 'Making a link…'}
            onFocus={(event) => event.target.select()}
            className="min-w-0 flex-1 rounded-lg border border-line bg-sunken px-3 py-1.5 text-sm text-muted"
          />
          <button
            type="button"
            onClick={copy}
            disabled={!link}
            className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-on-accent hover:bg-accent-hover disabled:opacity-40"
          >
            {copied ? 'Copied' : 'Copy link'}
          </button>
        </div>
      )}
      <div className="flex justify-between gap-2">
        <button
          type="button"
          onClick={stop}
          disabled={!link}
          className="rounded-lg border border-danger/40 px-3 py-1.5 text-sm text-danger hover:bg-danger/10 disabled:opacity-40"
        >
          Stop sharing
        </button>
        <button type="button" onClick={onClose} className="rounded-lg border border-line px-3 py-1.5 text-sm hover:border-faint">
          Done
        </button>
      </div>
    </Dialog>
  )
}
