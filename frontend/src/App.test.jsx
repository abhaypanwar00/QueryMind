import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import App from './App.jsx'
import { CONNECTED, DATABASES, fakeServer, LOCAL_ME, UPLOADED } from './test/server.js'

const CLARIFY = {
  status: 'clarify',
  clarification: {
    question: 'By "revenue", do you mean gross revenue or net revenue?',
    options: [
      { label: 'gross revenue', description: 'Before discounts.' },
      { label: 'net revenue', description: 'After discounts.' },
    ],
    term: 'revenue',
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

// Settings sits in the account menu at the bottom of the sidebar.
async function openSettings(user) {
  await user.click(await screen.findByRole('button', { name: 'Settings' }))
}

// One click on the + next to the Databases heading.
async function openAddDatabase(user) {
  await user.click(await screen.findByRole('button', { name: 'Add database' }))
}

async function pickDatabase(user, name) {
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))
  await user.click(await sidebar.findByRole('button', { name }))
}
const clarifyThenAnswer = (body) => (body.clarifications.length ? ANSWER : CLARIFY)

beforeEach(() => localStorage.clear())
afterEach(() => vi.unstubAllGlobals())

it('asks, clarifies, answers and saves the chat', async () => {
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
  // "Remember for this database" is ticked by default, so the choice was saved too.
  expect([...server.choices.values()].map((c) => [c.database, c.term, c.choice])).toEqual([
    ['retail', 'revenue', 'net revenue'],
  ])
})

it('does not save a choice when remembering is unticked', async () => {
  const user = userEvent.setup()
  start({ answer: clarifyThenAnswer })
  await user.type(await screen.findByLabelText('Question'), 'What was revenue in 2025?{Enter}')
  await user.click(await screen.findByRole('checkbox', { name: /Remember for this database/ }))
  await user.click(await screen.findByRole('button', { name: /net revenue/ }))
  expect(await screen.findByText('Net revenue in 2025 was 1,932,468.46.')).toBeInTheDocument()
  expect(server.choices.size).toBe(0)
})

it('says which saved choice an answer used, and forgets it from the receipt', async () => {
  const user = userEvent.setup()
  const receipt = {
    complete: true,
    lines: [{ kind: 'saved', text: '“revenue” means net revenue', detail: 'your saved choice for this database', choice_id: 1 }],
  }
  start({ answer: () => ({ ...ANSWER, receipt, saved_choices: [{ id: 1, term: 'revenue', choice: 'net revenue' }] }) })
  server.choices.set(1, { id: 1, database: 'retail', term: 'revenue', choice: 'net revenue' })
  await user.type(await screen.findByLabelText('Question'), 'What was revenue in 2025?{Enter}')
  await screen.findByText('Net revenue in 2025 was 1,932,468.46.')

  await user.click(await screen.findByRole('button', { name: 'How I read this' }))
  const panel = within(screen.getByRole('region', { name: 'How I read this' }))
  expect(panel.getByText('“revenue” means net revenue')).toBeInTheDocument()

  await user.click(screen.getByRole('button', { name: 'The Thought Process' }))
  await user.click(screen.getByRole('button', { name: 'Forget' }))
  await screen.findByText(/Forgotten: you will be asked/)
  expect(server.choices.size).toBe(0)
})

it('shows why a question was declined', async () => {
  const user = userEvent.setup()
  start({ answer: () => ({ status: 'declined', message: 'There is no salary data.', warnings: [] }) })
  await user.click(await screen.findByText('How many orders?'))
  const card = within(await screen.findByRole('note', { name: "I can't answer this" }))
  expect(card.getByText('There is no salary data.')).toBeInTheDocument()
})

it('explains when the server cannot be reached', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new TypeError('Failed to fetch'))))
  render(<App />)
  expect(await screen.findByText(/Cannot reach the QueryMind server/)).toBeInTheDocument()
})

it('starts a new chat with the shortcut and focuses the box with /', async () => {
  const user = userEvent.setup()
  start({ answer: clarifyThenAnswer })
  await user.click(await screen.findByText('How many orders?'))
  await screen.findByText(/do you mean gross revenue or net revenue/)

  await user.keyboard('{Control>}k{/Control}')
  expect(screen.queryByRole('button', { name: 'Edit question' })).not.toBeInTheDocument()
  // A new chat shows the start screen, with the question box in its middle.
  expect(screen.getByRole('heading', { name: 'What would you like to know about retail?' })).toBeInTheDocument()
  const fresh = screen.getByLabelText('Question')
  expect(fresh).toHaveValue('')
  await waitFor(() => expect(fresh).toHaveFocus()) // ready to type, though the box was replaced

  // The New chat button does the same, from an open chat.
  const sidebar = within(screen.getByRole('navigation', { name: 'Sidebar' }))
  await user.click(sidebar.getByRole('button', { name: 'How many orders?' }))
  await screen.findByRole('button', { name: 'Edit question' })
  await user.click(sidebar.getByRole('button', { name: /New chat/ }))
  await waitFor(() => expect(screen.getByLabelText('Question')).toHaveFocus())

  const box = screen.getByLabelText('Question')
  box.blur()
  await user.keyboard('/')
  expect(box).toHaveFocus()
})

it('switches theme and remembers the choice', async () => {
  const user = userEvent.setup()
  start()
  await openSettings(user)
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

  // How it was understood sits behind an icon under the question.
  const reading = await screen.findByRole('button', { name: 'How I read this' })
  expect(screen.queryByText('How many orders were placed in 2026?')).not.toBeInTheDocument()
  await user.click(reading)
  expect(reading).toHaveAttribute('aria-expanded', 'true')
  const panel = within(screen.getByRole('region', { name: 'How I read this' }))
  expect(panel.getByText('Understood as')).toBeInTheDocument()
  expect(panel.getByText('How many orders were placed in 2026?')).toBeInTheDocument()
  await user.keyboard('{Escape}')
  expect(screen.queryByRole('region', { name: 'How I read this' })).not.toBeInTheDocument()
  expect(asks().at(-1).body.history).toEqual([
    {
      question: 'How many orders were placed in 2025?',
      sql: 'SELECT COUNT(*) FROM orders',
      columns: ['n'],
      rows: [[9602]],
      row_count: 1,
      summary: 'Net revenue in 2025 was 1,932,468.46.',
      assumptions: [],
      clarifications: [],
      asked: '',
    },
  ])
})

it('sends no history when conversation memory is off', async () => {
  const user = userEvent.setup()
  start({ answer: () => ANSWER })
  await openSettings(user)
  expect(await screen.findByText(/Recommended for Gemini 3\.5 Flash Lite \(Google\) on a free plan: 6/)).toBeInTheDocument()
  await user.selectOptions(screen.getByLabelText('Conversation memory'), 'Off')
  await user.click(screen.getByRole('button', { name: 'Close settings' }))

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

  // Deleting asks first: Cancel keeps the chat, Delete removes it.
  await user.click(sidebar.getByRole('button', { name: 'Options for chat: How many orders?' }))
  await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
  const confirm = within(screen.getByRole('dialog', { name: 'Delete chat?' }))
  expect(confirm.getByText(/“How many orders\?” will be deleted for good/)).toBeInTheDocument()
  await user.click(confirm.getByRole('button', { name: 'Cancel' }))
  expect(server.chats.size).toBe(1)
  await user.click(sidebar.getByRole('button', { name: 'Options for chat: How many orders?' }))
  await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
  await user.click(within(screen.getByRole('dialog', { name: 'Delete chat?' })).getByRole('button', { name: 'Delete' }))
  await waitFor(() => expect(server.chats.size).toBe(0))
  expect(sidebar.queryByRole('button', { name: 'How many orders?' })).not.toBeInTheDocument()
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
  expect(link.querySelector('svg[aria-hidden="true"]')).not.toBeNull() // the provider's logo
  expect(screen.getByRole('heading', { name: 'Sign in to QueryMind' })).toBeInTheDocument()
  // What QueryMind does, beside the sign-in.
  const features = within(screen.getByRole('list', { name: 'What QueryMind does' }))
  expect(features.getAllByRole('listitem').map((item) => item.querySelector('h3').textContent)).toEqual([
    'Ask in plain English',
    'Answers you can check',
    'Bring your own data',
    'Private by default',
  ])
  expect(screen.getByRole('alert')).toHaveTextContent('Sign-in did not complete')
  expect(screen.getByRole('link', { name: 'Privacy' })).toHaveAttribute('href', '/privacy')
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
  // The account row opens Settings on Account: no menu in between.
  await user.click(sidebar.getByRole('button', { name: 'Settings' }))
  expect(screen.queryByRole('menu')).not.toBeInTheDocument()
  expect(screen.getByRole('tab', { name: 'Account' })).toHaveAttribute('aria-selected', 'true')
  const settings = within(screen.getByRole('dialog', { name: 'Settings' }))
  expect(settings.getByText('ada@example.com')).toBeInTheDocument()
  expect(await settings.findByText('Google')).toBeInTheDocument() // signed in with
  expect(settings.getByText('14 March 2026')).toBeInTheDocument() // member since
  expect(settings.getByText('2 of 10')).toBeInTheDocument() // databases
  expect(settings.getByText('12.5 of 200 MB')).toBeInTheDocument() // storage
  expect(settings.getByText('6 of 10')).toBeInTheDocument() // free questions left today, as counted down
  // Signing out asks first; Cancel keeps you signed in.
  await user.click(settings.getByRole('button', { name: 'Sign out' }))
  await user.click(within(screen.getByRole('dialog', { name: 'Sign out?' })).getByRole('button', { name: 'Cancel' }))
  expect(server.calls.some((c) => c.url === '/auth/logout')).toBe(false)
  // "Add your API key" under the box opens Settings on the key tab.
  await user.click(screen.getByRole('button', { name: 'Close settings' }))
  await user.click(screen.getByRole('button', { name: 'Add your API key' }))
  expect(screen.getByRole('tab', { name: 'Model & API key' })).toHaveAttribute('aria-selected', 'true')
})

it('exports every chat and clears them all from Settings → Privacy', async () => {
  const user = userEvent.setup()
  server = fakeServer()
  const now = new Date().toISOString()
  const turn = { id: 't1', question: 'How many orders?', clarifications: [], status: 'answered', response: { ...ANSWER } }
  server.chats.set('c1', { id: 'c1', database: 'retail', title: 'Order count', updated_at: now, turns: [turn] })
  server.chats.set('c2', { id: 'c2', database: 'retail', title: 'Revenue', updated_at: now, turns: [turn] })
  vi.stubGlobal('fetch', server.fetch)
  URL.createObjectURL = vi.fn(() => 'blob:all')
  URL.revokeObjectURL = vi.fn()
  let saved = null
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function () {
    saved = this.download
  })
  render(<App />)
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))
  await sidebar.findByRole('button', { name: 'Order count' })

  await openSettings(user)
  expect(screen.getByRole('tab', { name: 'General' })).toHaveAttribute('aria-selected', 'true') // no sign-in
  await user.click(screen.getByRole('tab', { name: 'Privacy' }))
  const privacy = within(screen.getByRole('dialog', { name: 'Settings' }))
  expect(privacy.getByRole('link', { name: /privacy policy/i })).toHaveAttribute('href', '/privacy')

  await user.click(privacy.getByRole('button', { name: 'Export' }))
  await waitFor(() => expect(saved).toMatch(/^querymind-chats-\d{4}-\d{2}-\d{2}\.md$/))
  const text = await URL.createObjectURL.mock.calls[0][0].text()
  expect(text).toContain('# Order count')
  expect(text).toContain('# Revenue')

  await user.click(privacy.getByRole('button', { name: 'Clear all chats' }))
  const asking = within(screen.getByRole('dialog', { name: 'Clear all chats?' }))
  expect(server.calls.some((c) => c.url === '/api/chats' && c.method === 'DELETE')).toBe(false) // asks first
  await user.click(asking.getByRole('button', { name: 'Clear all chats' }))
  await waitFor(() => expect(server.chats.size).toBe(0))
  expect(sidebar.queryByRole('button', { name: 'Order count' })).not.toBeInTheDocument()
})

it('adds an own key in Settings and sends it with questions', async () => {
  const user = userEvent.setup()
  start({ me: { ...LOCAL_ME }, answer: () => ANSWER })
  await openSettings(user)
  await user.click(screen.getByRole('tab', { name: 'Model & API key' }))
  await user.click(await screen.findByRole('button', { name: 'Use your own key instead' }))
  await user.selectOptions(screen.getByLabelText('Provider'), 'openai')
  expect(screen.getByRole('link', { name: 'Get an OpenAI key' })).toHaveAttribute('href', 'https://platform.openai.com/api-keys')
  await user.type(screen.getByLabelText('API key'), 'sk-user')
  // Not a password field, so browsers don't offer to save the key as a password on Save.
  const field = screen.getByLabelText('API key')
  expect(field).toHaveAttribute('type', 'text')
  expect(field).toHaveAttribute('autocomplete', 'off')
  expect(field).toHaveAttribute('data-1p-ignore')
  expect(field).toHaveAttribute('data-lpignore', 'true')
  expect(field).toHaveAttribute('data-bwignore')
  await user.click(screen.getByRole('button', { name: 'Check key' }))
  expect(await screen.findByLabelText('Model')).toHaveValue('gpt-b') // the suggested model
  expect(screen.getByRole('radio', { name: 'free' })).toBeDisabled() // OpenAI has no free tier
  const check = server.calls.find((c) => c.url === '/api/models')
  expect(check.headers['X-QueryMind-Key']).toBe('sk-user')
  await user.click(screen.getByRole('button', { name: 'Save' }))
  expect(screen.getByText('Your OpenAI key · paid plan')).toBeInTheDocument()
  expect(JSON.parse(localStorage.getItem('querymind.model'))).toEqual({
    provider: 'openai',
    model: 'gpt-b',
    plan: 'paid',
    key: 'sk-user',
  })
  await user.click(screen.getByRole('button', { name: 'Close settings' }))

  await user.type(screen.getByLabelText('Question'), 'Revenue?{Enter}')
  await waitFor(() => expect(asks()).toHaveLength(1))
  expect(asks()[0].headers).toMatchObject({ 'X-QueryMind-Key': 'sk-user', 'X-QueryMind-Model': 'openai:gpt-b' })
})

it('adds a database, describes it automatically, renames it and deletes it from its menu', async () => {
  const user = userEvent.setup()
  start({ answer: () => ANSWER })
  await openAddDatabase(user)
  const file = new File(['region,amount\nNorth,10\n'], 'sales.csv', { type: 'text/csv' })
  await user.upload(screen.getByLabelText('Files'), file)
  expect(screen.getByText('sales.csv')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Upload' }))

  const upload = server.calls.find((c) => c.url === '/api/databases' && c.method === 'POST')
  expect(upload.body.getAll('files').map((f) => f.name)).toEqual(['sales.csv'])
  expect(upload.headers['Content-Type']).toBeUndefined() // the browser sets the multipart boundary

  // The new database is selected and described without asking: its example questions appear.
  const sidebar = within(screen.getByRole('navigation', { name: 'Sidebar' }))
  await waitFor(() => expect(sidebar.getByRole('button', { name: /^sales/ })).toHaveAttribute('aria-current', 'true'))
  expect(await screen.findByRole('button', { name: /Total sales by region\?/ })).toBeInTheDocument()
  const described = server.calls.find((c) => c.url === '/api/databases/db-1/describe' && c.method === 'POST')
  expect(described.body).toEqual({ rename: true }) // no name was typed: the model names it
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument() // no notes to fill in

  await user.type(screen.getByLabelText('Question'), 'Total?{Enter}')
  await waitFor(() => expect(server.chats.size).toBe(1))
  expect(asks()[0].body.database).toBe('db-1')

  // Rename it in place from its menu.
  await user.click(sidebar.getByRole('button', { name: 'Options for database: sales' }))
  await user.click(screen.getByRole('menuitem', { name: 'Rename' }))
  const name = sidebar.getByLabelText('Database name')
  await user.clear(name)
  await user.type(name, 'Sales 2025{Enter}')
  await waitFor(() => expect(sidebar.getByRole('button', { name: /^Sales 2025/ })).toBeInTheDocument())
  expect(server.calls.find((c) => c.url === '/api/databases/db-1' && c.method === 'PATCH').body).toEqual({ name: 'Sales 2025' })

  // Delete it: it asks first, naming what goes with it.
  await user.click(sidebar.getByRole('button', { name: 'Options for database: Sales 2025' }))
  await user.click(screen.getByRole('menuitem', { name: 'Delete' }))
  const confirm = within(screen.getByRole('dialog', { name: 'Delete database?' }))
  expect(confirm.getByText(/its chats and verified queries/)).toBeInTheDocument()
  await user.click(confirm.getByRole('button', { name: 'Delete' }))
  await waitFor(() => expect(sidebar.queryByRole('button', { name: /^Sales 2025/ })).not.toBeInTheDocument())
  expect(sidebar.getByRole('button', { name: /^retail/ })).toHaveAttribute('aria-current', 'true')
  expect(sidebar.queryByText('Total?')).not.toBeInTheDocument() // its chat went with it
})

it('offers only the schema in the menu of a shared database', async () => {
  const user = userEvent.setup()
  start()
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))
  expect(await sidebar.findByRole('button', { name: 'retail' })).toBeInTheDocument() // the name only
  expect(sidebar.queryByText(/7 tables/)).not.toBeInTheDocument()
  await user.click(await sidebar.findByRole('button', { name: 'Options for database: retail' }))
  expect(screen.getAllByRole('menuitem').map((item) => item.textContent)).toEqual(['Schema'])
  await user.click(screen.getByRole('menuitem', { name: 'Schema' }))
  expect(await screen.findByRole('dialog', { name: 'Schema' })).toBeInTheDocument()
})

it('shows why an upload was refused', async () => {
  const user = userEvent.setup()
  start()
  server.fetch.mockImplementationOnce(() =>
    Promise.resolve({ ok: false, status: 400, json: () => Promise.resolve({ detail: 'Unsupported file type: a.txt.' }) }),
  )
  await openAddDatabase(user)
  await user.upload(screen.getByLabelText('Files'), new File(['x'], 'a.csv'))
  await user.click(screen.getByRole('button', { name: 'Upload' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('Unsupported file type: a.txt.')
})

it('asks for an own key before questions about an uploaded database', async () => {
  const user = userEvent.setup()
  const me = {
    auth_enabled: true,
    user: { id: 'u1', email: 'ada@example.com', name: 'Ada', avatar_url: null },
    providers: [],
    demo: { limit: 10, remaining: 7 },
  }
  start({ me, databases: [...DATABASES, UPLOADED] })
  expect(await screen.findByText(/Free demo: 7 of 10/)).toBeInTheDocument()
  await pickDatabase(user, /^sales/)
  expect(await screen.findByText(/Questions about your own databases use your own API key/)).toBeInTheDocument()
  expect(screen.queryByText(/Free demo/)).not.toBeInTheDocument()
  await user.type(screen.getByLabelText('Question'), 'Total?{Enter}')
  expect(screen.getByRole('button', { name: 'Ask' })).toBeDisabled()
  expect(asks()).toHaveLength(0)
})

it('connects a live database, tests it, and edits it without retyping the password', async () => {
  const user = userEvent.setup()
  start()
  await openAddDatabase(user)
  await user.click(screen.getByRole('tab', { name: 'Connect a database' }))
  expect(screen.getByLabelText('Port')).toHaveAttribute('placeholder', '3306')
  await user.click(screen.getByRole('radio', { name: 'PostgreSQL' }))
  expect(screen.getByLabelText('Port')).toHaveAttribute('placeholder', '5432')
  const adding = within(screen.getByRole('dialog', { name: 'Add a database' }))
  expect(adding.getByLabelText('Schema')).toHaveAttribute('placeholder', 'public')
  await user.click(screen.getByRole('radio', { name: 'MySQL' }))
  expect(adding.queryByLabelText('Schema')).not.toBeInTheDocument()

  await user.type(screen.getByLabelText('Host'), 'db.example.com')
  await user.type(screen.getByLabelText('Database'), 'shop')
  await user.type(screen.getByLabelText('User'), 'reader')
  await user.type(screen.getByLabelText('Password'), 'pw-123')
  await user.click(screen.getByRole('button', { name: 'Test connection' }))
  expect(await screen.findByRole('status')).toHaveTextContent('Connected to MySQL 8.4.0 · 1 table')
  expect(screen.getByText('This database user can change data.')).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: 'Connect' }))

  const sent = server.calls.find((c) => c.url === '/api/databases/connect')
  expect(sent.body).toMatchObject({ engine: 'mysql', host: 'db.example.com', port: null, password: 'pw-123' })
  // Its connection is edited from its menu in the sidebar.
  const sidebar = within(screen.getByRole('navigation', { name: 'Sidebar' }))
  await user.click(await sidebar.findByRole('button', { name: 'Options for database: shop' }))
  await user.click(screen.getByRole('menuitem', { name: 'Edit connection' }))
  const dialog = within(await screen.findByRole('dialog', { name: 'Connection' }))
  expect(await dialog.findByText('MySQL · db.example.com/shop')).toBeInTheDocument()
  expect(dialog.getByLabelText('Password')).toHaveAttribute('placeholder', 'Unchanged')
  await user.clear(dialog.getByLabelText('Port'))
  await user.type(dialog.getByLabelText('Port'), '3307')
  await user.click(dialog.getByRole('button', { name: 'Test connection' }))
  expect(await dialog.findByRole('status')).toHaveTextContent('Connected to MySQL 8.4.0')
  const retest = server.calls.find((c) => c.url === '/api/databases/cn-1/connection/test')
  expect(retest.body).toMatchObject({ port: 3307, password: '' }) // the saved password is used
  await user.click(dialog.getByRole('button', { name: 'Save connection' }))
  expect(await dialog.findByText('Connection saved.')).toBeInTheDocument()
  const update = server.calls.find((c) => c.url === '/api/databases/cn-1/connection' && c.method === 'PUT')
  expect(update.body).toMatchObject({ port: 3307, password: '' }) // an empty password keeps the saved one
  expect(update.body.has_password).toBeUndefined()

  await user.click(dialog.getByRole('button', { name: 'Close connection' }))

  await user.click(sidebar.getByRole('button', { name: 'Options for database: shop' }))
  await user.click(screen.getByRole('menuitem', { name: 'Refresh tables' }))
  expect(await screen.findByText('Tables and columns read again.')).toBeInTheDocument()
  expect(server.calls.some((c) => c.url === '/api/databases/cn-1/refresh')).toBe(true)
})

it('asks for an own key before questions about a connected database', async () => {
  const user = userEvent.setup()
  const me = {
    auth_enabled: true,
    user: { id: 'u1', email: 'ada@example.com', name: 'Ada', avatar_url: null },
    providers: [],
    demo: { limit: 10, remaining: 7 },
  }
  start({ me, databases: [...DATABASES, CONNECTED] })
  await pickDatabase(user, /^shop/)
  expect(await screen.findByText(/Questions about your own databases use your own API key/)).toBeInTheDocument()
  const sidebar = within(screen.getByRole('navigation', { name: 'Sidebar' }))
  await user.click(sidebar.getByRole('button', { name: 'Options for database: shop' }))
  expect(screen.getAllByRole('menuitem').map((item) => item.textContent)).toEqual([
    'Schema',
    'Rename',
    'Edit connection',
    'Refresh tables',
    'Delete',
  ])
})

it('explains an earlier answer and offers the other calculation as a question', async () => {
  const user = userEvent.setup()
  const profit = {
    ...ANSWER,
    explanation: { summary: 'The jacket.', steps: [], assumptions: ['Refunds are not subtracted.'] },
  }
  const explained = {
    status: 'explained',
    message: 'No. Profit was sales minus cost; refunds were not used.',
    suggested_question: 'Which product had the highest profit after refunds?',
    interpreted_question: 'Were refunds subtracted from each product profit?',
    warnings: [],
  }
  const replies = [profit, explained, ANSWER]
  start({ answer: () => replies.shift() })
  await user.type(await screen.findByLabelText('Question'), 'Most profitable product?{Enter}')
  await screen.findByText('The jacket.')
  await user.type(screen.getByLabelText('Question'), 'did you subtract refunds?{Enter}')
  expect(await screen.findByText('No. Profit was sales minus cost; refunds were not used.')).toBeInTheDocument()
  expect(asks()[1].body.history[0].assumptions).toEqual(['Refunds are not subtracted.'])

  await user.click(screen.getByRole('button', { name: /Ask: Which product had the highest profit after refunds/ }))
  await waitFor(() => expect(asks()).toHaveLength(3))
  expect(asks()[2].body.question).toBe('Which product had the highest profit after refunds?')
  expect(asks()[2].body.history[1]).toMatchObject({ sql: null, summary: explained.message })
})

it('asks again by itself once when the connection drops before the answer', async () => {
  const user = userEvent.setup()
  start({ answer: () => ANSWER })
  const original = server.fetch.getMockImplementation()
  let streams = 0
  server.fetch.mockImplementation((url, options) => {
    if (url === '/api/ask/stream' && ++streams === 1) {
      return Promise.resolve(new Response(new ReadableStream({ start: (c) => c.error(new TypeError('network error')) })))
    }
    return original(url, options)
  })
  await user.type(await screen.findByLabelText('Question'), 'Revenue?{Enter}')
  expect(await screen.findByText('Net revenue in 2025 was 1,932,468.46.')).toBeInTheDocument()
  expect(streams).toBe(2) // the dropped one and the one asked again
  expect(screen.queryByRole('alert', { name: 'Lost connection' })).not.toBeInTheDocument()
})

it('retries a question that failed, in place', async () => {
  const user = userEvent.setup()
  start({ answer: () => ANSWER })
  const original = server.fetch.getMockImplementation()
  let failures = 0
  server.fetch.mockImplementation((url, options) => {
    if (url === '/api/ask/stream' && failures < 2) {
      failures += 1 // asked again once by itself; the second failure is shown
      return Promise.reject(new TypeError('network error'))
    }
    return original(url, options)
  })
  await user.type(await screen.findByLabelText('Question'), 'Revenue?{Enter}')
  const card = within(await screen.findByRole('alert', { name: 'Lost connection' }))
  expect(card.getByText(/couldn't reach the server/)).toBeInTheDocument()
  await user.click(card.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByText('Net revenue in 2025 was 1,932,468.46.')).toBeInTheDocument()
  const main = within(screen.getByRole('main'))
  expect(main.getAllByRole('heading', { name: 'Revenue?' })).toHaveLength(1) // retried in place
})

it('limits questions to 2,000 characters and shows the count near the limit', async () => {
  start()
  const box = await screen.findByLabelText('Question')
  expect(box).toHaveAttribute('maxlength', '2000')
  expect(screen.queryByText(/\/ 2,000/)).not.toBeInTheDocument()
  await userEvent.setup().click(box)
  await userEvent.paste('x'.repeat(1900))
  expect(screen.getByText('1,900 / 2,000')).toBeInTheDocument()
})

it('shows the result first, and its summary below it when the explanation arrives', async () => {
  const user = userEvent.setup()
  const later = { summary: 'Explained a moment later.', steps: ['Add it up.'], assumptions: [] }
  let release
  const hold = new Promise((resolve) => (release = resolve))
  start({ answer: () => ({ ...ANSWER, explanation: null, explanation_pending: true, later, hold }) })
  await user.type(await screen.findByLabelText('Question'), 'Revenue?{Enter}')
  // The result is shown at once; the summary is still being written, below it.
  const result = await screen.findByText('1,932,468.46')
  const writing = screen.getByRole('status', { name: 'Explaining' })
  expect(result.compareDocumentPosition(writing) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  release()
  const summary = await screen.findByText('Explained a moment later.')
  expect(result.compareDocumentPosition(summary) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  await waitFor(() => expect(server.chats.size).toBe(1))
  const [saved] = server.chats.values()
  expect(saved.turns[0].response.explanation.summary).toBe('Explained a moment later.')
  expect(saved.turns[0].response.explanation_pending).toBe(false)
})

it("lists the databases and shows the selected one's chats by date", async () => {
  const user = userEvent.setup()
  server = fakeServer({ databases: [...DATABASES, UPLOADED] })
  const now = new Date().toISOString()
  const lastYear = new Date(Date.now() - 400 * 86_400_000).toISOString()
  server.chats.set('c1', { id: 'c1', database: 'retail', title: 'Revenue today?', updated_at: now, turns: [] })
  server.chats.set('c2', { id: 'c2', database: 'retail', title: 'Old revenue?', updated_at: lastYear, turns: [] })
  server.chats.set('c3', { id: 'c3', database: 'db-1', title: 'Sales by region?', updated_at: now, turns: [] })
  vi.stubGlobal('fetch', server.fetch)
  render(<App />)

  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))
  expect(await sidebar.findByRole('button', { name: 'Revenue today?' })).toBeInTheDocument()
  expect(sidebar.getByRole('button', { name: /^retail/ })).toHaveAttribute('aria-current', 'true')
  expect(sidebar.getByRole('button', { name: /^sales/ })).toHaveAttribute('title', '1 table · Uploaded') // a tooltip, not a line
  const chats = within(sidebar.getByRole('region', { name: 'Chats' }))
  expect(within(chats.getByRole('region', { name: 'Today' })).getByText('Revenue today?')).toBeInTheDocument()
  expect(within(chats.getByRole('region', { name: 'Older' })).getByText('Old revenue?')).toBeInTheDocument()
  expect(chats.queryByText('Sales by region?')).not.toBeInTheDocument()

  await pickDatabase(user, /^sales/)
  expect(sidebar.getByRole('button', { name: /^sales/ })).toHaveAttribute('aria-current', 'true')
  expect(await chats.findByRole('button', { name: 'Sales by region?' })).toBeInTheDocument()
  expect(chats.queryByText('Revenue today?')).not.toBeInTheDocument()
})

it('opens Settings with the shortcut and confirms before deleting the account', async () => {
  const user = userEvent.setup()
  const me = {
    auth_enabled: true,
    user: { id: 'u1', email: 'ada@example.com', name: 'Ada Lovelace', avatar_url: null },
    providers: [],
    demo: { limit: 10, remaining: 7 },
  }
  start({ me })
  await screen.findByRole('navigation', { name: 'Sidebar' })
  await user.keyboard('{Control>},{/Control}')
  const settings = screen.getByRole('dialog', { name: 'Settings' })
  expect(within(settings).getByRole('tab', { name: 'General' })).toHaveAttribute('aria-selected', 'true')

  await user.click(within(settings).getByRole('tab', { name: 'Account' }))
  expect(within(settings).getByText('ada@example.com')).toBeInTheDocument()
  await user.click(within(settings).getByRole('button', { name: 'Delete account' }))
  const confirm = within(screen.getByRole('dialog', { name: 'Delete your account?' }))
  expect(confirm.getByText(/every database you uploaded or connected/)).toBeInTheDocument()
  await user.click(confirm.getByRole('button', { name: 'Cancel' }))
  expect(screen.queryByRole('dialog', { name: 'Delete your account?' })).not.toBeInTheDocument()
  expect(server.calls.some((c) => c.url === '/api/account' && c.method === 'DELETE')).toBe(false) // nothing was deleted
})

it('names a new chat after its first answer, and renames and pins chats', async () => {
  const user = userEvent.setup()
  start({ answer: () => ANSWER, title: 'Net revenue, 2025' })
  await user.type(await screen.findByLabelText('Question'), 'What was net revenue in 2025?{Enter}')
  const sidebar = within(screen.getByRole('navigation', { name: 'Sidebar' }))
  expect(await sidebar.findByRole('button', { name: 'Net revenue, 2025' })).toBeInTheDocument()
  expect(asks()[0].body.title).toBe(true)
  await waitFor(() => expect([...server.chats.values()][0]?.title).toBe('Net revenue, 2025'))
  await user.type(screen.getByLabelText('Question'), 'And in 2024?{Enter}')
  await waitFor(() => expect(asks()).toHaveLength(2))
  expect(asks()[1].body.title).toBeUndefined() // only a chat's first question names it

  await user.click(sidebar.getByRole('button', { name: 'Options for chat: Net revenue, 2025' }))
  await user.click(screen.getByRole('menuitem', { name: 'Rename' }))
  const box = sidebar.getByRole('textbox', { name: 'Chat title' })
  await user.clear(box)
  await user.type(box, 'Revenue check{Enter}')
  expect(sidebar.getByRole('button', { name: 'Revenue check' })).toBeInTheDocument()
  await waitFor(() => expect(server.calls.some((c) => c.method === 'PATCH' && c.body?.title === 'Revenue check')).toBe(true))

  await user.click(sidebar.getByRole('button', { name: 'Options for chat: Revenue check' }))
  await user.click(screen.getByRole('menuitem', { name: 'Pin' }))
  expect(within(sidebar.getByRole('region', { name: 'Pinned' })).getByText('Revenue check')).toBeInTheDocument()
  await user.click(sidebar.getByRole('button', { name: 'Options for chat: Revenue check' }))
  expect(screen.getByRole('menuitem', { name: 'Unpin' })).toBeInTheDocument()
})

it('shows the three databases used last, and the rest under Show all', async () => {
  const user = userEvent.setup()
  const extra = (id) => ({ ...UPLOADED, id, name: id })
  start({ databases: [...DATABASES, UPLOADED, CONNECTED, extra('hr'), extra('stock')] })
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))
  const box = within(sidebar.getByRole('region', { name: 'Databases' }))
  await box.findByRole('button', { name: /^retail/ })
  const listed = () => box.getAllByRole('listitem')
  expect(listed()).toHaveLength(3)
  expect(box.queryByRole('button', { name: /^stock/ })).not.toBeInTheDocument()

  await user.click(box.getByRole('button', { name: 'Show all (5)' }))
  await user.click(box.getByRole('button', { name: /^stock/ }))
  expect(box.getByRole('button', { name: /^stock/ })).toHaveAttribute('aria-current', 'true')
  await user.click(box.getByRole('button', { name: 'Show less' }))
  expect(listed()).toHaveLength(3)
  expect(listed()[0]).toHaveTextContent(/^stock/) // used last, so first
  expect(box.getByRole('button', { name: /^retail/ })).toBeInTheDocument()
})

it('starts a chat from an example card on the start screen', async () => {
  const user = userEvent.setup()
  start({ answer: () => ANSWER })
  expect(await screen.findByRole('heading', { name: 'What would you like to know about retail?' })).toBeInTheDocument()
  const card = await screen.findByRole('button', { name: DATABASES[0].examples[0] })
  await user.click(card)
  await waitFor(() => expect(asks()).toHaveLength(1))
  expect(asks()[0].body.question).toBe(DATABASES[0].examples[0])
  expect(await screen.findByText('1,932,468.46')).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: /What would you like to know/ })).not.toBeInTheDocument()
  expect(screen.getAllByLabelText('Question')).toHaveLength(1) // the box moved to the bottom
})

it('offers the tables, or to describe the database, when it has no example questions', async () => {
  const user = userEvent.setup()
  start({ databases: [{ ...UPLOADED, examples: [] }] })
  expect(await screen.findByRole('button', { name: /Look at the tables/ })).toBeInTheDocument()
  await user.click(screen.getByRole('button', { name: /Describe this database/ }))
  expect(await screen.findByRole('button', { name: /Total sales by region\?/ })).toBeInTheDocument()
})

it('lists saved choices in Settings and beside their definitions, each with Forget', async () => {
  const user = userEvent.setup()
  const glossary = [
    { term: 'gross revenue', definition: 'Before discounts.', aliases: [], sql: '', options: [] },
    { term: 'net revenue', definition: 'After discounts.', aliases: [], sql: '', options: [] },
    { term: 'revenue', definition: 'Either.', aliases: [], sql: '', options: ['gross revenue', 'net revenue'] },
    { term: 'new customers', definition: 'Either.', aliases: [], sql: '', options: ['sign-ups', 'first-time buyers'] },
  ]
  start({ retailGlossary: glossary })
  const saved = { database: 'retail', database_name: 'retail', applies: true, created_at: '2026-12-01T10:00:00+00:00' }
  server.choices.set(1, { ...saved, id: 1, term: 'revenue', choice: 'net revenue' })
  server.choices.set(2, { ...saved, id: 2, term: 'turnover', choice: 'net sales', applies: false })

  await user.click(await screen.findByRole('button', { name: 'Schema' }))
  const schema = within(await screen.findByRole('dialog', { name: 'Schema' }))
  await user.click(schema.getByRole('tab', { name: 'Definitions' }))
  expect(await schema.findByText(/Your saved choice: net revenue/)).toBeInTheDocument()
  expect(schema.getByText('QueryMind asks which of sign-ups or first-time buyers you mean.')).toBeInTheDocument()
  await user.click(schema.getByRole('button', { name: 'Forget your saved choice for revenue' }))
  await waitFor(() => expect(schema.queryByText(/Your saved choice/)).not.toBeInTheDocument())
  expect(server.choices.has(1)).toBe(false)
  await user.keyboard('{Escape}')

  await openSettings(user)
  await user.click(screen.getByRole('tab', { name: 'Saved choices' }))
  const list = within(await screen.findByRole('list', { name: 'Saved choices' }))
  expect(list.getByText(/no longer matches the definitions/)).toBeInTheDocument()
  await user.click(list.getByRole('button', { name: 'Forget what “turnover” means in retail' }))
  expect(await screen.findByText('No saved choices.')).toBeInTheDocument()
  expect(server.choices.size).toBe(0)
})

it('shows the schema as a map, table cards and definitions', async () => {
  const user = userEvent.setup()
  start({ databases: [{ ...UPLOADED, examples: [] }] })
  await user.click(await screen.findByRole('button', { name: 'Schema' }))
  const window_ = within(await screen.findByRole('dialog', { name: 'Schema' }))
  expect(window_.getByRole('tab', { name: 'Map' })).toHaveAttribute('aria-selected', 'true')
  await user.click(await window_.findByRole('button', { name: /^Sales: 2 rows/ }))
  expect(window_.getByRole('tab', { name: 'Tables' })).toHaveAttribute('aria-selected', 'true')
  const card = within(window_.getByRole('region', { name: 'Sales' }))
  expect(card.getByText('region')).toBeInTheDocument()
  expect(card.getByText('Text')).toBeInTheDocument()
  expect(card.getByText('Number')).toBeInTheDocument()
})

it('edits a question in its bubble, keeps versions, and branches into a new chat', async () => {
  const user = userEvent.setup()
  let n = 0
  start({ answer: (body) => ({ ...ANSWER, rows: [[++n]], explanation: { summary: `Answer to ${body.question}`, steps: [], assumptions: [] } }) })
  await user.type(await screen.findByLabelText('Question'), 'Revenue in 2025?{Enter}')
  expect(await screen.findByText('Answer to Revenue in 2025?')).toBeInTheDocument()
  await user.type(screen.getByLabelText('Question'), 'And in 2026?{Enter}')
  expect(await screen.findByText('Answer to And in 2026?')).toBeInTheDocument()

  // Edit the first question in place: a second version, with nothing after it yet.
  const main = within(screen.getByRole('main'))
  await user.click(main.getAllByRole('button', { name: 'Edit question' })[0])
  const box = screen.getByLabelText('Edited question')
  expect(box).toHaveValue('Revenue in 2025?')
  await user.clear(box)
  await user.type(box, 'Revenue in 2024?{Enter}')
  expect(await screen.findByText('Answer to Revenue in 2024?')).toBeInTheDocument()
  expect(screen.queryByText('Answer to And in 2026?')).not.toBeInTheDocument()
  expect(main.getByRole('group', { name: 'Version 2 of 2' })).toBeInTheDocument()
  expect(asks().at(-1).body.history).toEqual([]) // the edited question starts the chat again

  // Back to version 1: its answer and the follow-up return.
  await user.click(main.getByRole('button', { name: 'Previous version' }))
  expect(screen.getByText('Answer to Revenue in 2025?')).toBeInTheDocument()
  expect(screen.getByText('Answer to And in 2026?')).toBeInTheDocument()

  // Branch from the first question: a new chat with just that question; the original is kept.
  await user.click(main.getAllByRole('button', { name: 'Branch from here' })[0])
  const sidebar = within(screen.getByRole('navigation', { name: 'Sidebar' }))
  expect(await sidebar.findByRole('button', { name: 'Revenue in 2025? (branch)' })).toHaveAttribute('aria-current', 'true')
  expect(screen.getByText('Answer to Revenue in 2025?')).toBeInTheDocument()
  expect(screen.queryByText('Answer to And in 2026?')).not.toBeInTheDocument()
  await waitFor(() => expect(server.chats.size).toBe(2))
})

it('copies a question and retries it as a new version', async () => {
  const user = userEvent.setup()
  const writeText = vi.fn(() => Promise.resolve())
  start({ answer: () => ANSWER })
  await user.type(await screen.findByLabelText('Question'), 'Revenue?{Enter}')
  await screen.findByText('Net revenue in 2025 was 1,932,468.46.')
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } })
  const main = within(screen.getByRole('main'))
  await user.click(main.getByRole('button', { name: 'Copy question' }))
  expect(writeText).toHaveBeenCalledWith('Revenue?')
  await user.click(main.getByRole('button', { name: 'Retry question' }))
  await waitFor(() => expect(asks()).toHaveLength(2))
  expect(await main.findByRole('group', { name: 'Version 2 of 2' })).toBeInTheDocument()
})

it('retries an answer by asking what to change, and suggests follow-ups', async () => {
  const user = userEvent.setup()
  start({ answer: (body) => ({ ...ANSWER, explanation: { summary: `Answer (${body.clarifications.join(', ') || 'first'})`, steps: [], assumptions: ['Cancelled orders are left out.'] } }) })
  await user.type(await screen.findByLabelText('Question'), 'How many orders?{Enter}')
  expect(await screen.findByText('Answer (first)')).toBeInTheDocument()
  const main = within(screen.getByRole('main'))

  // Retry asks what to change, sending what the answer assumed.
  await user.click(main.getByRole('button', { name: 'Retry' }))
  const card = within(await screen.findByRole('region', { name: 'What should change?' }))
  expect(card.getByText('Which orders should count?')).toBeInTheDocument()
  const sent = server.calls.find((c) => c.url === '/api/refine').body
  expect(sent).toMatchObject({ question: 'How many orders?', assumptions: ['Cancelled orders are left out.'] })
  await user.click(card.getByRole('button', { name: /Include cancelled orders/ }))
  expect(await screen.findByText('Answer (Include cancelled orders)')).toBeInTheDocument()
  expect(main.getByRole('group', { name: 'Version 2 of 2' })).toBeInTheDocument()
  expect(asks().at(-1).body.clarifications).toEqual(['Include cancelled orders'])

  // Follow-ups: chips that ask the question.
  await user.click(main.getByRole('button', { name: 'Suggest follow-ups' }))
  await user.click(await main.findByRole('button', { name: 'Ask: Revenue by channel?' }))
  await waitFor(() => expect(asks().at(-1).body.question).toBe('Revenue by channel?'))
  expect(main.queryByRole('button', { name: 'Ask: Revenue by month?' })).not.toBeInTheDocument()
})

it('sets and clears the date relative questions are answered for in the schema window', async () => {
  const user = userEvent.setup()
  start({ databases: [{ ...UPLOADED, examples: [] }] })
  await user.click(await screen.findByRole('button', { name: 'Schema' }))
  const window_ = within(await screen.findByRole('dialog', { name: 'Schema' }))
  expect(await window_.findByText(/Today, for relative dates:/)).toBeInTheDocument()
  expect(window_.getByText('the current date')).toBeInTheDocument()

  await user.click(window_.getByRole('button', { name: 'Edit the date for relative questions' }))
  fireEvent.change(window_.getByLabelText('Date for relative questions'), { target: { value: '2025-12-31' } })
  await user.click(window_.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(server.notes.get('db-1')?.today).toBe('2025-12-31'))
  expect(await window_.findByText('December 31, 2025')).toBeInTheDocument()

  await user.click(window_.getByRole('button', { name: 'Edit the date for relative questions' }))
  await user.click(window_.getByRole('button', { name: 'Use the current date' }))
  await waitFor(() => expect(server.notes.get('db-1')?.today).toBeNull())
  expect(await window_.findByText('the current date')).toBeInTheDocument()
})

it('sets the currency of money amounts in the schema window', async () => {
  const user = userEvent.setup()
  start({ databases: [{ ...UPLOADED, examples: [] }] })
  await user.click(await screen.findByRole('button', { name: 'Schema' }))
  const window_ = within(await screen.findByRole('dialog', { name: 'Schema' }))
  expect(await window_.findByText(/Money:/)).toBeInTheDocument()
  expect(window_.getByText('not set')).toBeInTheDocument()

  await user.click(window_.getByRole('button', { name: 'Edit the currency' }))
  await user.type(window_.getByLabelText('Currency code'), 'inr')
  await user.click(window_.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(server.notes.get('db-1')?.currency).toBe('INR'))
  expect(await window_.findByText('INR (₹)')).toBeInTheDocument()

  await user.click(window_.getByRole('button', { name: 'Edit the currency' }))
  await user.clear(window_.getByLabelText('Currency code'))
  await user.click(window_.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(server.notes.get('db-1')?.currency).toBeNull())
})

it('edits the description and adds a definition in the schema window', async () => {
  const user = userEvent.setup()
  start({ databases: [{ ...UPLOADED, examples: [] }] })
  await user.click(await screen.findByRole('button', { name: 'Schema' }))
  const window_ = within(await screen.findByRole('dialog', { name: 'Schema' }))

  await user.click(await window_.findByRole('button', { name: 'Edit description' }))
  await user.type(window_.getByLabelText('Description'), 'Sales by region')
  await user.click(window_.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(server.notes.get('db-1')?.description).toBe('Sales by region'))
  expect(await window_.findByText(/Sales by region/)).toBeInTheDocument()

  await user.click(window_.getByRole('tab', { name: 'Definitions' }))
  await user.click(window_.getByRole('button', { name: 'Add definition' }))
  await user.type(window_.getByLabelText('Term'), 'turnover')
  await user.type(window_.getByLabelText('Meaning'), 'Total amount')
  await user.click(window_.getByRole('button', { name: 'Save' }))
  await waitFor(() =>
    expect(server.notes.get('db-1')?.glossary).toEqual([
      { term: 'turnover', definition: 'Total amount', aliases: [], sql: '', options: [] },
    ]),
  )
  expect(server.notes.get('db-1').description).toBe('Sales by region') // the rest is kept
  expect(await window_.findByText('Total amount')).toBeInTheDocument()

  await user.click(window_.getByRole('button', { name: 'Edit turnover' }))
  await user.clear(window_.getByLabelText('Meaning'))
  await user.type(window_.getByLabelText('Meaning'), 'Sum of amount')
  await user.click(window_.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(server.notes.get('db-1').glossary[0].definition).toBe('Sum of amount'))
  await user.click(await window_.findByRole('button', { name: 'Delete turnover' }))
  const confirm = within(screen.getByRole('dialog', { name: 'Delete definition?' }))
  expect(confirm.getByText(/“turnover” will be removed/)).toBeInTheDocument()
  await user.click(confirm.getByRole('button', { name: 'Delete' }))
  await waitFor(() => expect(server.notes.get('db-1').glossary).toEqual([]))
})

it('offers to add a database when there are none', async () => {
  const user = userEvent.setup()
  start({ databases: [] })
  await user.click(await screen.findByRole('button', { name: /Add a database/ }))
  expect(await screen.findByRole('dialog', { name: 'Add a database' })).toBeInTheDocument()
})

it('says why follow-ups could not be suggested', async () => {
  const user = userEvent.setup()
  start({ answer: () => ANSWER })
  const original = server.fetch.getMockImplementation()
  server.fetch.mockImplementation((url, options) =>
    url === '/api/follow-ups'
      ? Promise.resolve({ ok: false, status: 429, json: () => Promise.resolve({ detail: "The model's rate limit or quota is used up (429)." }) })
      : original(url, options),
  )
  await user.type(await screen.findByLabelText('Question'), 'Revenue?{Enter}')
  await user.click(await screen.findByRole('button', { name: 'Suggest follow-ups' }))
  expect(await screen.findByText(/The model is busy/)).toBeInTheDocument()
  expect(screen.queryByText(/No follow-ups/)).not.toBeInTheDocument()
})

it('stops a question while it is being answered, and tries it again', async () => {
  const user = userEvent.setup()
  start({ answer: () => ANSWER })
  const original = server.fetch.getMockImplementation()
  let hang = true
  server.fetch.mockImplementation((url, options) => {
    if (url === '/api/ask/stream' && hang) {
      // A slow answer: it only ends when the request is cancelled.
      return new Promise((_, reject) =>
        options.signal.addEventListener('abort', () => reject(new DOMException('The user aborted a request.', 'AbortError'))),
      )
    }
    return original(url, options)
  })
  await user.type(await screen.findByLabelText('Question'), 'Revenue?{Enter}')
  await user.click(await screen.findByRole('button', { name: 'Stop' }))
  const note = within(await screen.findByRole('note', { name: 'Stopped' }))
  expect(screen.queryByText(/Cannot reach/)).not.toBeInTheDocument() // a stop, not a lost connection
  expect(screen.getByRole('button', { name: 'Ask' })).toBeInTheDocument() // the box is back

  // Try again can be stopped too: the first run's clean-up does not take the second run's place.
  await user.click(note.getByRole('button', { name: 'Try again' }))
  await user.click(await screen.findByRole('button', { name: 'Stop' }))
  const again = within(await screen.findByRole('note', { name: 'Stopped' }))

  hang = false
  await user.click(again.getByRole('button', { name: 'Try again' }))
  expect(await screen.findByText('Net revenue in 2025 was 1,932,468.46.')).toBeInTheDocument()
  expect(screen.queryByRole('note', { name: 'Stopped' })).not.toBeInTheDocument()
})

it('keeps a question running while another chat is open, and stops only the open chat', async () => {
  const user = userEvent.setup()
  start({ answer: () => ANSWER })
  const original = server.fetch.getMockImplementation()
  const asked = []
  server.fetch.mockImplementation((url, options) => {
    if (url !== '/api/ask/stream') return original(url, options)
    asked.push(JSON.parse(options.body).question)
    return new Promise((_, reject) =>
      options.signal.addEventListener('abort', () => reject(new DOMException('Stopped.', 'AbortError'))),
    )
  })
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))
  await user.type(await screen.findByLabelText('Question'), 'Revenue?{Enter}')
  await screen.findByRole('button', { name: 'Stop' })

  // Another chat: ask there too, then stop it.
  await user.click(sidebar.getByRole('button', { name: /New chat/ }))
  await user.type(screen.getByLabelText('Question'), 'Orders?{Enter}')
  await user.click(await screen.findByRole('button', { name: 'Stop' }))
  await screen.findByRole('note', { name: 'Stopped' })

  // The first chat's question is still being answered, and was not asked again.
  await user.click(sidebar.getByRole('button', { name: 'Revenue?' }))
  expect(await screen.findByRole('button', { name: 'Stop' })).toBeInTheDocument()
  expect(screen.queryByRole('note', { name: 'Stopped' })).not.toBeInTheDocument()
  expect(asked).toEqual(['Revenue?', 'Orders?']) // nothing was asked again
})

it('searches databases and the chats of every database from one box above them', async () => {
  const user = userEvent.setup()
  server = fakeServer({ databases: [...DATABASES, UPLOADED] })
  const now = new Date().toISOString()
  server.chats.set('r1', { id: 'r1', database: 'retail', title: 'Revenue by month', updated_at: now, turns: [] })
  server.chats.set('r2', { id: 'r2', database: 'retail', title: 'Returns', updated_at: now, turns: [] })
  server.chats.set('s1', { id: 's1', database: 'db-1', title: 'Sales revenue by region', updated_at: now, turns: [] })
  vi.stubGlobal('fetch', server.fetch)
  render(<App />)
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))
  await sidebar.findByRole('button', { name: 'Returns' })

  const search = sidebar.getByRole('searchbox', { name: 'Search databases and chats' })
  await user.type(search, 'revenue')
  const results = within(sidebar.getByRole('region', { name: 'Search results' }))
  const again = () => within(sidebar.getByRole('region', { name: 'Search results' })) // after the box was cleared
  // Chats from both databases, each with its database's name.
  expect(results.getByRole('button', { name: /^Revenue by month.*retail/ })).toBeInTheDocument()
  expect(results.getByRole('button', { name: /^Sales revenue by region.*sales/ })).toBeInTheDocument()
  expect(results.queryByRole('button', { name: /^Returns/ })).not.toBeInTheDocument()
  expect(sidebar.queryByRole('region', { name: 'Chats' })).not.toBeInTheDocument()

  await user.clear(search)
  await user.type(search, 'sal')
  expect(again().getByRole('button', { name: /^sales$/ })).toBeInTheDocument() // the database itself
  await user.clear(search)
  await user.type(search, 'zebra')
  expect(again().getByText('Nothing matches “zebra”.')).toBeInTheDocument()
  await user.keyboard('{Escape}')
  expect(search).toHaveValue('')
  expect(sidebar.getByRole('button', { name: 'Returns' })).toBeInTheDocument()

  // Opening a chat of another database switches to it and clears the search.
  await user.type(search, 'region')
  await user.click(again().getByRole('button', { name: /^Sales revenue by region/ }))
  expect(search).toHaveValue('')
  expect(await sidebar.findByRole('button', { name: 'Sales revenue by region' })).toHaveAttribute('aria-current', 'true')
  expect(sidebar.getByRole('button', { name: 'sales' })).toHaveAttribute('aria-current', 'true')
})

it('drills into a row of the result with ready questions', async () => {
  const user = userEvent.setup()
  const channels = {
    ...ANSWER,
    columns: ['sales_channel', 'orders'],
    rows: [['web', 4773], ['app', 3415]],
    row_count: 2,
    chart: { type: 'bar', x: 'sales_channel', y: ['orders'], options: ['bar'] },
  }
  start({ answer: () => channels })
  await user.type(await screen.findByLabelText('Question'), 'Orders by channel?{Enter}')
  await user.click(await screen.findByRole('radio', { name: 'Table' }))
  await user.click(screen.getByRole('button', { name: 'Ask about web' }))
  const menu = within(screen.getByRole('menu', { name: 'Ask about web' }))
  expect(menu.getByText('web · 4,773 orders')).toBeInTheDocument()
  await user.click(menu.getByRole('menuitem', { name: 'What made up orders for web?' }))
  await waitFor(() => expect(asks().at(-1).body.question).toBe('What made up orders for web?'))
  expect(asks().at(-1).body.history).toHaveLength(1) // asked in the same chat

  await user.click((await screen.findAllByRole('button', { name: 'Ask about app' }))[0])
  await user.click(screen.getByRole('menuitem', { name: /Ask your own about app/ }))
  const box = screen.getByLabelText('Question')
  expect(box).toHaveValue('About app: ')
  expect(box).toHaveFocus()
})

it('exports a chat as Markdown or prints it', async () => {
  const user = userEvent.setup()
  server = fakeServer()
  const turn = { id: 't1', question: 'How many orders?', clarifications: [], status: 'answered', response: { ...ANSWER } }
  server.chats.set('c1', { id: 'c1', database: 'retail', title: 'Order count', updated_at: new Date().toISOString(), turns: [turn] })
  vi.stubGlobal('fetch', server.fetch)
  URL.createObjectURL = vi.fn(() => 'blob:chat')
  URL.revokeObjectURL = vi.fn()
  let saved = null
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function () {
    saved = this.download
  })
  render(<App />)
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))

  // The chat is not open: it is fetched first.
  await user.click(await sidebar.findByRole('button', { name: 'Options for chat: Order count' }))
  await user.click(screen.getByRole('menuitem', { name: 'Download as MD' }))
  await waitFor(() => expect(saved).toBe('order-count.md'))
  const text = await URL.createObjectURL.mock.calls[0][0].text()
  expect(text).toContain('# Order count')
  expect(text).toContain('## How many orders?')
  expect(text).toContain('Net revenue in 2025 was 1,932,468.46.')

  window.print = vi.fn()
  await user.click(sidebar.getByRole('button', { name: 'Options for chat: Order count' }))
  await user.click(screen.getByRole('menuitem', { name: 'Download as PDF' }))
  await waitFor(() => expect(window.print).toHaveBeenCalled())
  expect(document.querySelector('.qm-print h1')).toHaveTextContent('Order count')
})

const SHARED_TURN = { id: 't1', question: 'How many orders?', clarifications: [], status: 'answered', response: { ...ANSWER } }

it('shares a chat by copying its link, from its menu or the header, and stops sharing in Settings', async () => {
  const user = userEvent.setup()
  server = fakeServer()
  server.chats.set('c1', { id: 'c1', database: 'retail', title: 'Order count', updated_at: new Date().toISOString(), turns: [SHARED_TURN] })
  vi.stubGlobal('fetch', server.fetch)
  render(<App />)
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))

  // The chat's menu: Share copies the link straight away and says so.
  await user.click(await sidebar.findByRole('button', { name: 'Options for chat: Order count' }))
  await user.click(screen.getByRole('menuitem', { name: 'Share' }))
  expect(await screen.findByText(/Link copied\. Anyone signed in with it can view this chat/)).toBeInTheDocument()
  expect(await navigator.clipboard.readText()).toMatch(/\/shared\/tok123$/)
  expect(sidebar.queryByLabelText('Shared')).not.toBeInTheDocument() // no icon on the row
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument() // no dialog in between

  // The header's Share does the same for the open chat.
  await navigator.clipboard.writeText('')
  await user.click(sidebar.getByRole('button', { name: 'Order count' }))
  await user.click(await screen.findByRole('button', { name: 'Share' }))
  await waitFor(async () => expect(await navigator.clipboard.readText()).toMatch(/\/shared\/tok123$/))

  // Stopping lives in Settings, with every shared chat.
  await openSettings(user)
  await user.click(screen.getByRole('tab', { name: 'Shared chats' }))
  const shared = within(screen.getByRole('list', { name: 'Shared chats' }))
  expect(shared.getByText('Order count')).toBeInTheDocument()
  expect(shared.getByText('retail')).toBeInTheDocument()
  await user.click(shared.getByRole('button', { name: 'Stop sharing Order count' }))
  await waitFor(() => expect(server.calls.some((c) => c.url === '/api/chats/c1/share' && c.method === 'DELETE')).toBe(true))
  expect(await screen.findByText('No shared chats.')).toBeInTheDocument()
  expect(sidebar.queryByLabelText('Shared')).not.toBeInTheDocument()
})

it('shows a shared chat read-only', async () => {
  server = fakeServer()
  server.chats.set('c1', { id: 'c1', database: 'retail', title: 'Order count', updated_at: '2026-12-01T10:00:00Z', turns: [SHARED_TURN], share_token: 'tok123' })
  vi.stubGlobal('fetch', server.fetch)
  window.history.pushState({}, '', '/shared/tok123')
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'Order count' })).toBeInTheDocument()
  expect(screen.getByText(/Shared chat · retail/)).toBeInTheDocument()
  expect(screen.getByText('Net revenue in 2025 was 1,932,468.46.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Copy reply' })).toBeInTheDocument()
  for (const name of ['Edit question', 'Retry question', 'Retry', 'Download', 'Suggest follow-ups']) {
    expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
  }
  expect(screen.queryByLabelText('Question')).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Go to QueryMind' })).toHaveAttribute('href', '/')
  window.history.pushState({}, '', '/')
})

it('says when a shared link no longer works, and signs in back to a shared chat', async () => {
  server = fakeServer()
  vi.stubGlobal('fetch', server.fetch)
  window.history.pushState({}, '', '/shared/gone')
  const { unmount } = render(<App />)
  expect(await screen.findByText(/This link does not work any more/)).toBeInTheDocument()
  unmount()

  window.history.pushState({}, '', '/shared/tok123')
  start({ me: { auth_enabled: true, user: null, providers: [{ id: 'google', label: 'Google', login_url: '/auth/google/login' }], demo: null } })
  const link = await screen.findByRole('link', { name: 'Continue with Google' })
  expect(link).toHaveAttribute('href', '/auth/google/login?next=%2Fshared%2Ftok123')
  window.history.pushState({}, '', '/')
})

it('has no keyboard shortcuts list: ? only types a question mark', async () => {
  const user = userEvent.setup()
  start()
  const box = await screen.findByLabelText('Question')
  box.blur()
  await user.keyboard('?')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  await user.type(box, 'Why?')
  expect(box).toHaveValue('Why?')
})

it('keeps hidden status text inside the chat area, so the page never scrolls past the app', async () => {
  start()
  await screen.findByLabelText('Question')
  // sr-only text is absolutely positioned: without a positioned main it would stretch the page.
  expect(screen.getByRole('main')).toHaveClass('relative')
})

it('opens a new chat on the database used last when the site is visited again', async () => {
  server = fakeServer({ databases: [...DATABASES, UPLOADED] })
  server.chats.set('c1', { id: 'c1', database: 'retail', title: 'Old chat', updated_at: new Date().toISOString(), turns: [] })
  vi.stubGlobal('fetch', server.fetch)
  localStorage.setItem('querymind.recentDatabases', JSON.stringify(['db-1', 'retail']))
  localStorage.setItem('querymind.openChat', 'c1') // remembered by an earlier version, across visits
  render(<App />)
  expect(await screen.findByRole('heading', { name: 'What would you like to know about sales?' })).toBeInTheDocument()
  expect(server.calls.some((c) => c.url === '/api/chats/c1')).toBe(false) // the old chat is not reopened
})

it('shows each part as soon as it arrives, while the rest still shimmers', async () => {
  server = fakeServer()
  server.chats.set('c1', { id: 'c1', database: 'retail', title: 'Revenue today?', updated_at: new Date().toISOString(), turns: [] })
  let release
  const databasesLater = new Promise((resolve) => (release = resolve))
  const original = server.fetch.getMockImplementation()
  server.fetch.mockImplementation((url, options) =>
    url === '/api/databases' ? databasesLater.then(() => original(url, options)) : original(url, options),
  )
  vi.stubGlobal('fetch', server.fetch)
  render(<App />)
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))
  expect(await sidebar.findByRole('button', { name: 'Revenue today?' })).toBeInTheDocument() // chats are here
  expect(sidebar.queryByRole('status', { name: 'Loading chats' })).not.toBeInTheDocument()
  expect(sidebar.getByRole('status', { name: 'Loading databases' })).toBeInTheDocument() // still on its way
  release()
  expect(await sidebar.findByRole('button', { name: 'retail' })).toBeInTheDocument()
  expect(sidebar.queryByRole('status', { name: 'Loading databases' })).not.toBeInTheDocument()
})

it('shows a spinner on Share until the link is copied', async () => {
  const user = userEvent.setup()
  server = fakeServer()
  server.chats.set('c1', { id: 'c1', database: 'retail', title: 'Order count', updated_at: new Date().toISOString(), turns: [SHARED_TURN] })
  let release
  const later = new Promise((resolve) => (release = resolve))
  const original = server.fetch.getMockImplementation()
  server.fetch.mockImplementation((url, options) =>
    url === '/api/chats/c1/share' ? later.then(() => original(url, options)) : original(url, options),
  )
  vi.stubGlobal('fetch', server.fetch)
  render(<App />)
  const sidebar = within(await screen.findByRole('navigation', { name: 'Sidebar' }))
  await user.click(await sidebar.findByRole('button', { name: 'Order count' }))
  const share = await screen.findByRole('button', { name: 'Share' })
  await user.click(share)
  expect(share).toHaveAttribute('aria-busy', 'true') // a spinner while the link is made and copied
  expect(share).toBeDisabled()
  release()
  expect(await screen.findByText(/Link copied/)).toBeInTheDocument()
  expect(share).not.toHaveAttribute('aria-busy', 'true')
})
