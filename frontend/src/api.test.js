import { afterEach, expect, it, vi } from 'vitest'

import { askStream, downloadCsv } from './api.js'
import { json, sseResponse } from './test/sse.js'

afterEach(() => vi.unstubAllGlobals())

it('streams steps and resolves to the answer, even when events are split across chunks', async () => {
  const answer = { status: 'answered', rows: [[3]] }
  const events = [
    ['step', { step: 'retrieve', label: 'Finding the relevant tables' }],
    ['step', { step: 'generate', label: 'Writing SQL', attempt: 1 }],
    ['result', answer],
  ]
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(sseResponse(events, 7))))
  const steps = []
  await expect(askStream({ question: 'q', database: 'retail' }, (s) => steps.push(s.step))).resolves.toEqual(answer)
  expect(steps).toEqual(['retrieve', 'generate'])
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({
    question: 'q',
    database: 'retail',
    clarifications: [],
    history: [],
  })
})

it('turns error events and failed requests into readable errors', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(sseResponse([['error', { status: 429, detail: 'Quota used up.' }]]))))
  await expect(askStream({ question: 'q' })).rejects.toThrow('Quota used up.')

  fetch.mockImplementation(() => json({ detail: "Unknown database 'x'." }, 404))
  await expect(askStream({ question: 'q', database: 'x' })).rejects.toThrow("Unknown database 'x'.")

  fetch.mockImplementation(() => Promise.reject(new TypeError('Failed to fetch')))
  await expect(askStream({ question: 'q' })).rejects.toThrow(/Cannot reach the QueryMind server/)
})

it('downloads the full result as a CSV file', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ ok: true, status: 200, blob: () => Promise.resolve(new Blob(['a\n1\n'])) })))
  URL.createObjectURL = vi.fn(() => 'blob:result')
  URL.revokeObjectURL = vi.fn()
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  await downloadCsv({ sql: 'SELECT 1', database: 'retail' })
  expect(fetch.mock.calls[0][0]).toBe('/api/export')
  expect(click).toHaveBeenCalledOnce()
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:result')
})
