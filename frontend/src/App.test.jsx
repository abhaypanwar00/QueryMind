import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import App from './App.jsx'
import { fakeServer, LOCAL_ME } from './test/server.js'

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
  explanation: { summary: 'Net revenue in 2025 was 1,932,468.46.', steps: ['Add it up.'], assumptions: [] },
  checks_passed: true,
  check_notes: null,
  warnings: [],
  verified: false,
  demo_remaining: null,
}

let server

function start(options) {
  server = fakeServer(options)
  vi.stubGlobal('fetch', server.fetch)
  return render(<App />)
}

const asks = () => server.calls.filter((c) => c.url === '/api/ask/stream')
const clarifyThenAnswer = (body) => (body.clarifications.length ? ANSWER : CLARIFY)

beforeEach(() => localStorage.clear())
afterEach(() => vi.unstubAllGlobals())

it('asks, clarifies, answers, saves the chat and a verified query', async () => {
  const user = userEvent.setup()
  start({ answer: clarifyThenAnswer })
  await user.type(await screen.findByLabelText('Question'), 'What was revenue in 2025?{Enter}')
  await user.click(await screen.findByRole('button', { name: /net revenue/ }))
  expect(await screen.findByText('Net revenue in 2025 was 1,932,468.46.')).toBeInTheDocument()
  expect(asks().map((c) => c.body.clarifications)).toEqual([[], ['net revenue']])

  await waitFor(() => expect(server.chats.size).toBe(1))
  const [saved] = server.chats.values()
  expect(saved.title).toBe('What was revenue in 2025?')
  expect(saved.turns[0].clarifications).toEqual(['net revenue'])

  await user.click(screen.getByRole('button', { name: 'Yes, save as verified' }))
  expect(await screen.findByText('Saved as a verified query')).toBeInTheDocument()
})

it('shows why a question was declined', async () => {
  const user = userEvent.setup()
  start({ answer: () => ({ status: 'declined', message: 'There is no salary data.', warnings: [] }) })
  await user.click(await screen.findByText('How many orders?'))
  expect(await screen.findByText("I can't answer this: There is no salary data.")).toBeInTheDocument()
})

it('explains when the server cannot be reached', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))))
  render(<App />)
  expect(await screen.findByText(/Cannot reach the QueryMind server/)).toBeInTheDocument()
})

it('edits a question, starts a new chat with the shortcut, and focuses with /', async () => {
  const user = userEvent.setup()
  start({ answer: clarifyThenAnswer })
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
})

it('switches theme and remembers the choice', async () => {
  const user = userEvent.setup()
  start()
  await user.click(await screen.findByRole('button', { name: 'Settings' }))
  await user.click(screen.getByRole('radio', { name: 'dark' }))
  expect(document.documentElement).toHaveClass('dark')
  expect(localStorage.getItem('querymind.theme')).toBe('dark')
})

it('sends earlier answers with a follow-up and shows how it was understood', async () => {
  const user = userEvent.setup()
  start({
    answer: (body) =>
      body.history.length
        ? { ...ANSWER, interpreted_question: 'How many orders were placed in 2026?' }
        : { ...ANSWER, sql: 'SELECT COUNT(*) FROM orders', rows: [[9602]], columns: ['n'] },
  })
  const box = await screen.findByLabelText('Question')
  await screen.findByText('How many orders?')
  await user.type(box, 'How many orders were placed in 2025?{Enter}')
  await screen.findByText('9,602')
  await user.type(box, 'And in 2026?{Enter}')

  expect(await screen.findByText('Interpreted as: How many orders were placed in 2026?')).toBeInTheDocument()
  expect(asks().at(-1).body.history).toEqual([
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
  start({ answer: () => ANSWER })
  await user.click(await screen.findByRole('button', { name: 'Settings' }))
  expect(await screen.findByText(/Recommended for google_genai:gemini-3.5-flash-lite on a free plan: 6/)).toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('Conversation memory'), 'Off')
  await user.click(screen.getByRole('button', { name: 'Done' }))

  const box = screen.getByLabelText('Question')
  await user.type(box, 'Revenue in 2025?{Enter}')
  await screen.findByText('1,932,468.46')
  await user.type(box, 'And in 2024?{Enter}')
  await waitFor(() => expect(asks()).toHaveLength(2))
  expect(asks().at(-1).body.history).toEqual([])
})

it('reopens the last chat after a reload, and opens or deletes saved chats', async () => {
  const user = userEvent.setup()
  const first = start({ answer: clarifyThenAnswer })
  await user.click(await screen.findByText('How many orders?'))
  await screen.findByText(/do you mean gross revenue or net revenue/)
  await waitFor(() => expect(server.chats.size).toBe(1))
  first.unmount()

  const saved = server.chats
  server = fakeServer({ answer: clarifyThenAnswer })
  for (const [id, chat] of saved) server.chats.set(id, chat)
  vi.stubGlobal('fetch', server.fetch)
  render(<App />)
  expect(await screen.findByText(/do you mean gross revenue or net revenue/)).toBeInTheDocument()

  const sidebar = within(screen.getByRole('navigation', { name: 'Sidebar' }))
  await user.keyboard('{Control>}k{/Control}')
  expect(screen.queryByText(/do you mean gross revenue/)).not.toBeInTheDocument()
  await user.click(sidebar.getByRole('button', { name: 'How many orders?' }))
  expect(await screen.findByText(/do you mean gross revenue/)).toBeInTheDocument()

  await user.click(sidebar.getByRole('button', { name: 'Delete chat: How many orders?' }))
  await waitFor(() => expect(server.chats.size).toBe(0))
  expect(sidebar.queryByRole('button', { name: 'Delete chat: How many orders?' })).not.toBeInTheDocument()
})

it('moves chats saved in the browser to the server once', async () => {
  localStorage.setItem(
    'querymind.chats',
    JSON.stringify([{ id: 'old', database: 'retail', updatedAt: 1, turns: [{ id: 't', question: 'Old question?', clarifications: [], status: 'declined', response: { status: 'declined', message: 'No.', warnings: [] } }] }]),
  )
  start()
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))
  expect(await sidebar.findByRole('button', { name: 'Old question?' })).toBeInTheDocument()
  expect(server.chats.get('old').title).toBe('Old question?')
  expect(localStorage.getItem('querymind.chats')).toBeNull()
})

it('asks people to sign in when sign-in is on', async () => {
  window.history.pushState({}, '', '/?signin=failed')
  start({
    me: {
      auth_enabled: true,
      user: null,
      providers: [{ id: 'google', label: 'Google', login_url: '/auth/google/login' }],
      demo: null,
    },
  })
  const link = await screen.findByRole('link', { name: 'Continue with Google' })
  expect(link).toHaveAttribute('href', '/auth/google/login')
  expect(screen.getByRole('alert')).toHaveTextContent('Sign-in did not complete')
  expect(server.calls.map((c) => c.url)).toEqual(['/api/me'])
  window.history.pushState({}, '', '/')
})

it('shows the free demo allowance and counts it down', async () => {
  const user = userEvent.setup()
  const me = {
    auth_enabled: true,
    user: { id: 'u1', email: 'ada@example.com', name: 'Ada', avatar_url: null },
    providers: [],
    demo: { limit: 10, remaining: 7 },
  }
  start({ me, answer: () => ({ ...ANSWER, demo_remaining: 6 }) })
  expect(await screen.findByText(/Free demo: 7 of 10 questions left today/)).toBeInTheDocument()
  await user.type(screen.getByLabelText('Question'), 'Revenue?{Enter}')
  expect(await screen.findByText(/Free demo: 6 of 10 questions left today/)).toBeInTheDocument()
  const sidebar = within(screen.getByRole('navigation', { name: 'Sidebar' }))
  expect(sidebar.getByText('Ada')).toBeInTheDocument()
})

it('adds an own key in Settings and sends it with questions', async () => {
  const user = userEvent.setup()
  start({ me: { ...LOCAL_ME }, answer: () => ANSWER })
  await user.click(await screen.findByRole('button', { name: 'Settings' }))
  await user.click(await screen.findByRole('button', { name: 'Use your own key instead' }))
  await user.selectOptions(screen.getByLabelText('Provider'), 'openai')
  expect(screen.getByRole('link', { name: 'Get an OpenAI key' })).toHaveAttribute('href', 'https://platform.openai.com/api-keys')
  await user.type(screen.getByLabelText('API key'), 'sk-user')
  await user.click(screen.getByRole('button', { name: 'Check key' }))
  expect(await screen.findByLabelText('Model')).toHaveValue('gpt-b') // the suggested model
  expect(screen.getByRole('radio', { name: 'free' })).toBeDisabled() // OpenAI has no free tier
  const check = server.calls.find((c) => c.url === '/api/models')
  expect(check.headers['X-QueryMind-Key']).toBe('sk-user')
  await user.click(screen.getByRole('button', { name: 'Save' }))
  expect(screen.getByText(/Using your OpenAI key with/)).toBeInTheDocument()
  expect(JSON.parse(localStorage.getItem('querymind.model'))).toEqual({
    provider: 'openai',
    model: 'gpt-b',
    plan: 'paid',
    key: 'sk-user',
  })
  await user.click(screen.getByRole('button', { name: 'Done' }))

  await user.type(screen.getByLabelText('Question'), 'Revenue?{Enter}')
  await waitFor(() => expect(asks()).toHaveLength(1))
  expect(asks()[0].headers).toMatchObject({ 'X-QueryMind-Key': 'sk-user', 'X-QueryMind-Model': 'openai:gpt-b' })
})
