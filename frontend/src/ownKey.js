// The person's own model and API key, kept only in this browser.

const KEY = 'querymind.model'

export function loadOwnKey() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY))
    return saved?.provider && saved?.key ? saved : null
  } catch {
    return null
  }
}

export function saveOwnKey(settings) {
  if (settings) localStorage.setItem(KEY, JSON.stringify(settings))
  else localStorage.removeItem(KEY)
}
