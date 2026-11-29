import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import App from './App.jsx'

const DATABASES = [
  { name: 'retail', description: 'A store.', tables: 7, examples: ['How many orders?'] },
]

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

let calls

function reply(body, status = 200) {
  return Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) })
}

beforeEach(() => {
  calls = []
  vi.stubGlobal(
    'fetch',
    vi.fn((url, options = {}) => {
      const body = options.body ? JSON.parse(options.body) : null
      calls.push({ url, body })
      if (url === '/api/databases') return reply(DATABASES)
      if (url === '/api/ask') return reply(body.clarifications.length ? ANSWER : CLARIFY)
      if (url === '/api/feedback') return reply({ saved: true, verified_id: 1 })
      return reply({ detail: 'not found' }, 404)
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
  const asks = calls.filter((c) => c.url === '/api/ask').map((c) => c.body)
  expect(asks).toEqual([
    { question: 'What was revenue in 2025?', database: 'retail', clarifications: [] },
    { question: 'What was revenue in 2025?', database: 'retail', clarifications: ['net revenue'] },
  ])

  await user.click(screen.getByRole('button', { name: 'Yes, save as verified' }))
  expect(await screen.findByText('Saved as a verified query.')).toBeInTheDocument()
  const feedback = calls.find((c) => c.url === '/api/feedback').body
  expect(feedback).toMatchObject({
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
      ? reply(DATABASES)
      : reply({ status: 'declined', message: 'There is no salary data.', warnings: [] }),
  )
  const user = userEvent.setup()
  render(<App />)
  await screen.findByText('How many orders?')
  await user.click(screen.getByText('How many orders?'))
  expect(await screen.findByText("I can't answer this: There is no salary data.")).toBeInTheDocument()
})

it('explains when the server cannot be reached', async () => {
  fetch.mockImplementation(() => Promise.reject(new TypeError('Failed to fetch')))
  render(<App />)
  await waitFor(() =>
    expect(screen.getByText(/Cannot reach the QueryMind server/)).toBeInTheDocument(),
  )
})
