import { columnLabel } from './format.js'

// Copy text to the clipboard. The Clipboard API only exists on secure pages (https or localhost),
// so fall back to the older copy command, which works on plain http too.
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    return
  } catch {
    // fall through to the fallback below
  }
  const box = Object.assign(document.createElement('textarea'), { value: text, readOnly: true })
  box.style.position = 'fixed'
  box.style.opacity = '0'
  document.body.append(box)
  box.select()
  const copied = document.execCommand?.('copy')
  box.remove()
  if (!copied) throw new Error('Copy failed')
}

const escapeHtml = (text) =>
  String(text).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c])
const cellText = (value) => (value === null || value === undefined ? '' : String(value).replace(/[\t\r\n]+/g, ' '))

// A result table as tab-separated text (pastes into spreadsheets as cells) and as an HTML table
// (pastes into documents and email as a table). Headings use the plain-word column names.
export function tableText(columns, rows) {
  const labels = columns.map(columnLabel)
  const text = [labels, ...rows].map((row) => row.map(cellText).join('\t')).join('\n')
  const head = labels.map((label) => `<th>${escapeHtml(label)}</th>`).join('')
  const body = rows.map((row) => `<tr>${row.map((v) => `<td>${escapeHtml(cellText(v))}</td>`).join('')}</tr>`).join('')
  const html = `<table><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`
  return { text, html }
}

// A whole reply: its summary, then its table (text for anywhere, HTML for documents and email).
export function replyText(summary, columns, rows) {
  const table = columns?.length && rows?.length ? tableText(columns, rows) : null
  const text = [summary, table?.text].filter(Boolean).join('\n\n')
  const html = `${summary ? `<p>${escapeHtml(summary)}</p>` : ''}${table?.html ?? ''}`
  return { text, html }
}

// Copy text and HTML together where the browser allows writing HTML, otherwise just the text.
export async function copyRich({ text, html }) {
  if (navigator.clipboard?.write && typeof ClipboardItem !== 'undefined') {
    try {
      await navigator.clipboard.write([
        new ClipboardItem({
          'text/plain': new Blob([text], { type: 'text/plain' }),
          'text/html': new Blob([html], { type: 'text/html' }),
        }),
      ])
      return
    } catch {
      // fall through to plain text
    }
  }
  await copyText(text)
}

// Copy a result table (see tableText).
export const copyTable = (columns, rows) => copyRich(tableText(columns, rows))
