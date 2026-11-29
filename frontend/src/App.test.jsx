import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import App from './App.jsx'
import { json, sseResponse } from './test/sse.js'

const DATABASES = [{ name: 'retail', description: 'A store.', tables: 7, examples: ['How many orders?'] }]

const CLARIFY = {
  status: 'clarify',
  clarification: {
    question: 'By "revenue", do you mean gross revenue or net revenue?',
    options: [
      { label: 'gross revenue', description: 'Before discounts.' },
      { label: 'net revenue', description: 'After discounts.' },
    ],
  },
  warnings: [],
}

const ANSWER = {
  status: 'answered',
  sql: 'SELECT SUM(x) AS net_revenue FROM t',
  columns: ['net_revenue'],
  rows: [[1932468.46]],
  row_count: 1,
  truncated: false,
  chart: { type: 'metric', x: null, y: ['net_revenue'] },
  explanation: {
    summary: 'Net revenue in 2025 was 1,932,468.46.',
    steps: ['Add up line sales after discounts.'],
    assumptions: ['Cancelled orders are excluded.'],
  },
  checks_passed: true,
  check_notes: null,
  warnings: [],
  verified: false,
}

const HEALTH = {
  status: 'ok',
  primary_model: 'google_genai:gemini-3.5-flash-lite',
  memory: { recommended: 6, reason: 'Gemini allows large prompts.', default: 5, max: 20, plan: 'free' },
}

const STEPS = [
  ['step', { step: 'retrieve', label: 'Finding the relevant tables' }],
  ['step', { step: 'generate', label: 'Writing SQL', attempt: 1 }],
]

let calls

beforeEach(() => {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn((url, options = {}) => {
      const body = options.body ? JSON.parse(options.body) : null
      calls.push({ url, body })
      if (url === '/api/databases') return json(DATABASES)
      if (url === '/api/health') return json(HEALTH)
      if (url === '/api/ask/stream') {
        const result = body.clarifications.length ? ANSWER : CLARIFY
        return Promise.resolve(sseResponse([...STEPS, ['result', result]]))
      }
      if (url === '/api/feedback') return json({ saved: true, verified_id: 1 })
      return json({ detail: 'not found' }, 404)
    }),
  )
})

afterEach(() => vi.unstubAllGlobals())

it('asks, clarifies, answers and saves a verified query', async () => {
  const user = userEvent.setup()
  render(<App />)
  expect(await screen.findByText('How many orders?')).toBeInTheDocument()

  await user.type(screen.getByLabelText('Question'), 'What was revenue in 2025?{Enter}')
  await user.click(await screen.findByRole('button', { name: /net revenue/ }))

  expect(await screen.findByText('Net revenue in 2025 was 1,932,468.46.')).toBeInTheDocument()
  expect(screen.getByText('1,932,468.46')).toBeInTheDocument()
  expect(screen.getByText('You chose: net revenue')).toBeInTheDocument()
  const asks = calls.filter((c) => c.url === '/api/ask/stream').map((c) => c.body)
  expect(asks).toEqual([
    { question: 'What was revenue in 2025?', database: 'retail', clarifications: [], history: [] },
    { question: 'What was revenue in 2025?', database: 'retail', clarifications: ['net revenue'], history: [] },
  ])

  await user.click(screen.getByRole('button', { name: 'Yes, save as verified' }))
  expect(await screen.findByText('Saved as a verified query')).toBeInTheDocument()
  expect(calls.find((c) => c.url === '/api/feedback').body).toMatchObject({
    question: 'What was revenue in 2025?',
    sql: ANSWER.sql,
    clarifications: ['net revenue'],
    rating: 'up',
    database: 'retail',
  })
})

it('shows why a question was declined', async () => {
  fetch.mockImplementation((url) =>
    url === '/api/databases'
      ? json(DATABASES)
      : Promise.resolve(sseResponse([['result', { status: 'declined', message: 'There is no salary data.', warnings: [] }]])),
  )
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByText('How many orders?'))
  expect(await screen.findByText("I can't answer this: There is no salary data.")).toBeInTheDocument()
})

it('explains when the server cannot be reached', async () => {
  fetch.mockImplementation(() => Promise.reject(new TypeError('Failed to fetch')))
  render(<App />)
  await waitFor(() => expect(screen.getByText(/Cannot reach the QueryMind server/)).toBeInTheDocument())
})

it('edits a question, starts a new chat with the shortcut, and focuses with /', async () => {
  const user = userEvent.setup()
  render(<App />)
  await user.click(await screen.findByText('How many orders?'))
  await screen.findByText(/do you mean gross revenue or net revenue/)

  await user.click(screen.getByRole('button', { name: 'Edit and ask again' }))
  const box = screen.getByLabelText('Question')
  expect(box).toHaveValue('How many orders?')
  expect(box).toHaveFocus()

  await user.keyboard('{Control>}k{/Control}')
  expect(screen.queryByRole('button', { name: 'Edit and ask again' })).not.toBeInTheDocument()
  expect(box).toHaveValue('')

  box.blur()
  await user.keyboard('/')
  expect(box).toHaveFocus()
  expect(box).toHaveValue('')
})

it('switches theme and remembers the choice', async () => {
  const user = userEvent.setup()
  render(<App />)
  await user.click(screen.getByRole('button', { name: 'Settings' }))
  await user.click(screen.getByRole('radio', { name: 'dark' }))
  expect(document.documentElement).toHaveClass('dark')
  expect(localStorage.getItem('querymind.theme')).toBe('dark')
  await user.click(screen.getByRole('radio', { name: 'light' }))
  expect(document.documentElement).not.toHaveClass('dark')
})

it('sends earlier answers with a follow-up and shows how it was understood', async () => {
  fetch.mockImplementation((url, options = {}) => {
    const body = options.body ? JSON.parse(options.body) : null
    calls.push({ url, body })
    if (url === '/api/databases') return json(DATABASES)
    if (url === '/api/health') return json(HEALTH)
    const followUp = body.history.length > 0
    const result = followUp
      ? { ...ANSWER, interpreted_question: 'How many orders were placed in 2026?' }
      : { ...ANSWER, sql: 'SELECT COUNT(*) FROM orders', rows: [[9602]], columns: ['n'] }
    return Promise.resolve(sseResponse([['result', result]]))
  })
  const user = userEvent.setup()
  render(<App />)
  const box = await screen.findByLabelText('Question')
  await screen.findByText('How many orders?')
  await user.type(box, 'How many orders were placed in 2025?{Enter}')
  await screen.findByText('9,602')
  await user.type(box, 'And in 2026?{Enter}')

  expect(await screen.findByText('Interpreted as: How many orders were placed in 2026?')).toBeInTheDocument()
  const followUp = calls.filter((c) => c.url === '/api/ask/stream').at(-1).body
  expect(followUp.question).toBe('And in 2026?')
  expect(followUp.history).toEqual([
    {
      question: 'How many orders were placed in 2025?',
      sql: 'SELECT COUNT(*) FROM orders',
      columns: ['n'],
      rows: [[9602]],
      row_count: 1,
      summary: 'Net revenue in 2025 was 1,932,468.46.',
    },
  ])
})

it('sends no history when conversation memory is off', async () => {
  const user = userEvent.setup()
  render(<App />)
  await user.click(screen.getByRole('button', { name: 'Settings' }))
  expect(await screen.findByText(/Recommended for google_genai:gemini-3.5-flash-lite on a free plan: 6/)).toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('Conversation memory'), 'Off')
  expect(localStorage.getItem('querymind.memory')).toBe('0')
  await user.click(screen.getByRole('button', { name: 'Done' }))

  const box = screen.getByLabelText('Question')
  await user.type(box, 'What was revenue in 2025?{Enter}')
  await user.click(await screen.findByRole('button', { name: /net revenue/ }))
  await screen.findByText('1,932,468.46')
  await user.type(box, 'And in 2024?{Enter}')
  await waitFor(() => expect(calls.filter((c) => c.url === '/api/ask/stream')).toHaveLength(3))
  expect(calls.filter((c) => c.url === '/api/ask/stream').at(-1).body.history).toEqual([])
})

it('keeps chats across reloads and can reopen or delete them', async () => {
  const user = userEvent.setup()
  const { unmount } = render(<App />)
  await user.click(await screen.findByText('How many orders?'))
  await screen.findByText(/do you mean gross revenue or net revenue/)
  unmount()

  render(<App />)
  expect(await screen.findByText(/do you mean gross revenue or net revenue/)).toBeInTheDocument()
  const sidebar = within(screen.getByRole('navigation', { name: 'Sidebar' }))
  expect(await sidebar.findByRole('button', { name: 'How many orders?', current: true })).toBeInTheDocument()

  await user.keyboard('{Control>}k{/Control}')
  expect(screen.queryByText(/do you mean gross revenue/)).not.toBeInTheDocument()
  await user.click(sidebar.getByRole('button', { name: 'How many orders?' }))
  expect(screen.getByText(/do you mean gross revenue/)).toBeInTheDocument()

  await user.click(sidebar.getByRole('button', { name: 'Delete chat: How many orders?' }))
  expect(sidebar.queryByRole('button', { name: 'Delete chat: How many orders?' })).not.toBeInTheDocument()
  expect(JSON.parse(localStorage.getItem('querymind.chats'))).toEqual([])
})
