import { afterEach, expect, it, vi } from 'vitest'

import { copyTable, copyText, replyText, tableText } from './clipboard.js'

afterEach(() => vi.unstubAllGlobals())

it('uses the Clipboard API when available', async () => {
  const writeText = vi.fn(() => Promise.resolve())
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  await copyText('SELECT 1')
  expect(writeText).toHaveBeenCalledWith('SELECT 1')
})

it('falls back to the copy command on pages without the Clipboard API', async () => {
  vi.stubGlobal('navigator', {})
  document.execCommand = vi.fn(() => true)
  await copyText('SELECT 1')
  expect(document.execCommand).toHaveBeenCalledWith('copy')
  expect(document.querySelector('textarea')).toBeNull() // the helper box is removed again

  document.execCommand = vi.fn(() => false)
  await expect(copyText('SELECT 1')).rejects.toThrow('Copy failed')
})

it('writes a table as tab-separated text for spreadsheets and as HTML for documents', () => {
  const { text, html } = tableText(['city', 'net_revenue'], [['Leeds', 120.5], ['Tab\tCity', null], ['<b>', 3]])
  expect(text).toBe('City\tNet revenue\nLeeds\t120.5\nTab City\t\n<b>\t3')
  expect(html).toContain('<th>Net revenue</th>')
  expect(html).toContain('<td>&lt;b&gt;</td>') // cell text is escaped
})

it('copies both forms when the browser allows, else the text', async () => {
  const write = vi.fn(() => Promise.resolve())
  vi.stubGlobal('ClipboardItem', class { constructor(items) { this.items = items } })
  vi.stubGlobal('navigator', { clipboard: { write } })
  await copyTable(['a'], [[1]])
  expect(Object.keys(write.mock.calls[0][0][0].items)).toEqual(['text/plain', 'text/html'])

  vi.unstubAllGlobals()
  const writeText = vi.fn(() => Promise.resolve())
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  await copyTable(['a'], [[1]])
  expect(writeText).toHaveBeenCalledWith('A\n1')
})

it('writes a whole reply: the summary, then the table', () => {
  const { text, html } = replyText('Mostly delivered.', ['status', 'orders'], [['delivered', 20054]])
  expect(text).toBe('Mostly delivered.\n\nStatus\tOrders\ndelivered\t20054')
  expect(html.startsWith('<p>Mostly delivered.</p><table>')).toBe(true)
  expect(replyText('Nothing matched.', [], []).text).toBe('Nothing matched.') // no table to add
})
