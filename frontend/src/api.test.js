import { afterEach, expect, it, vi } from 'vitest'

import { askStream, downloadResult } from './api.js'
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

it('asks for a chat title and passes it on after the answer', async () => {
  const answer = { status: 'answered', rows: [[3]], explanation_pending: true }
  const events = [
    ['result', answer],
    ['explanation', { summary: 'Three.' }],
    ['title', { title: 'Customer count' }],
  ]
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(sseResponse(events, 5))))
  const titles = []
  const result = await askStream({ question: 'q', database: 'retail', title: true }, null, {
    onTitle: (title) => titles.push(title),
  })
  expect(result).toEqual({ status: 'answered', rows: [[3]], explanation: { summary: 'Three.' }, explanation_pending: false })
  expect(titles).toEqual(['Customer count'])
  expect(JSON.parse(fetch.mock.calls[0][1].body).title).toBe(true)
})

it('turns error events and failed requests into readable errors', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(sseResponse([['error', { status: 429, detail: 'Quota used up.' }]]))))
  await expect(askStream({ question: 'q' })).rejects.toThrow('Quota used up.')

  fetch.mockImplementation(() => json({ detail: "Unknown database 'x'." }, 404))
  await expect(askStream({ question: 'q', database: 'x' })).rejects.toThrow("Unknown database 'x'.")

  fetch.mockImplementation(() => Promise.reject(new TypeError('Failed to fetch')))
  await expect(askStream({ question: 'q' })).rejects.toThrow(/Cannot reach the QueryMind server/)
})

it('marks a dropped connection, but not an error from the server, so the question can be asked again', async () => {
  const broken = () => new Response(new ReadableStream({ start: (c) => c.error(new TypeError('network error')) }))
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(broken())))
  const lost = await askStream({ question: 'q' }).catch((error) => error)
  expect(lost.message).toMatch(/connection to QueryMind was lost/)
  expect(lost.dropped).toBe(true)

  fetch.mockImplementation(() => Promise.reject(new TypeError('Failed to fetch')))
  expect((await askStream({ question: 'q' }).catch((error) => error)).dropped).toBe(true)

  fetch.mockImplementation(() => Promise.resolve(sseResponse([['error', { status: 500, detail: 'Broken.' }]])))
  expect((await askStream({ question: 'q' }).catch((error) => error)).dropped).toBeUndefined()
})

it('downloads the full result in the chosen format, named by the server', async () => {
  const headers = new Headers({ 'Content-Disposition': 'attachment; filename="revenue-2025.xlsx"' })
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ ok: true, status: 200, headers, blob: () => Promise.resolve(new Blob(['x'])) })))
  URL.createObjectURL = vi.fn(() => 'blob:result')
  URL.revokeObjectURL = vi.fn()
  let named = null
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function () {
    named = this.download
  })
  await downloadResult({ sql: 'SELECT 1', database: 'retail', format: 'xlsx', title: 'Revenue 2025?' })
  expect(fetch.mock.calls[0][0]).toBe('/api/export')
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ sql: 'SELECT 1', database: 'retail', format: 'xlsx', title: 'Revenue 2025?' })
  expect(named).toBe('revenue-2025.xlsx')
  expect(click).toHaveBeenCalledOnce()
  expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:result')
})
