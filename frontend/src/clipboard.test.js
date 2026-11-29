import { afterEach, expect, it, vi } from 'vitest'

import { copyText } from './clipboard.js'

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
