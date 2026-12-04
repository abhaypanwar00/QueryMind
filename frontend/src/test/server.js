import { vi } from 'vitest'

import { json, sseResponse } from './sse.js'

export const DATABASES = [
  { id: 'retail', name: 'retail', kind: 'shared', description: 'A store.', tables: 7, examples: ['How many orders?'] },
]

export const HEALTH = {
  status: 'ok',
  primary_model: 'google_genai:gemini-3.5-flash-lite',
  memory: { recommended: 6, reason: 'Gemini allows large prompts.', default: 5, max: 20, plan: 'free' },
}

export const PROVIDERS = [
  {
    id: 'google_genai',
    label: 'Google Gemini',
    key_url: 'https://aistudio.google.com/apikey',
    free_tier: true,
    memory: { free: { turns: 6, reason: 'Gemini free.' }, paid: { turns: 12, reason: 'Paid.' } },
  },
  {
    id: 'openai',
    label: 'OpenAI',
    key_url: 'https://platform.openai.com/api-keys',
    free_tier: false,
    memory: { free: { turns: 12, reason: 'No free tier.' }, paid: { turns: 12, reason: 'No free tier.' } },
  },
]

export const LOCAL_ME = {
  auth_enabled: false,
  user: { id: 'local', email: null, name: 'Local user', avatar_url: null },
  providers: [],
  demo: null,
}

export const ACCOUNT = {
  created_at: '2026-03-14T09:30:00+00:00',
  sign_in_with: ['Google'],
  databases: { used: 2, max: 10 },
  storage: { used_mb: 12.5, max_mb: 200 },
  demo: { limit: 10, remaining: 7 },
}

export const UPLOADED = {
  id: 'db-1',
  name: 'sales',
  kind: 'uploaded',
  description: '',
  tables: 1,
  examples: [],
  source: 'csv',
  size_bytes: 8192,
}

export const CONNECTED = {
  id: 'cn-1',
  name: 'shop',
  kind: 'connected',
  engine: 'MySQL',
  host: 'db.example.com',
  description: '',
  tables: 1,
  examples: [],
}

export const CONNECTION = {
  engine: 'mysql',
  host: 'db.example.com',
  port: 3306,
  database: 'shop',
  username: 'reader',
  schema: '',
  ssl: 'require',
  has_password: true,
}

const WRITE_WARNING = 'This database user can change data.'

export const SALES_SCHEMA = {
  name: 'db-1',
  uploaded: true,
  description: '',
  examples: [],
  tables: [
    {
      name: 'sales',
      description: '',
      rows: 2,
      columns: [
        { name: 'region', type: 'TEXT', primary_key: false, note: '' },
        { name: 'amount', type: 'INTEGER', primary_key: false, note: '' },
      ],
      foreign_keys: [],
    },
  ],
  glossary: [],
}

export const DRAFT = {
  description: 'Sales by region.',
  today: null,
  examples: ['Total sales by region?'],
  tables: { sales: { description: 'One row per region', columns: { amount: 'In euros' } } },
  glossary: [{ term: 'turnover', definition: 'Total amount', aliases: [], sql: '', options: [] }],
}

const EMPTY_NOTES = { description: '', today: null, currency: null, examples: [], tables: {}, glossary: [] }
const done = () => Promise.resolve({ ok: true, status: 204, json: () => Promise.resolve(null) })

// A fake QueryMind server: keeps chats and databases in memory and answers questions with
// `answer(body)`.
export function fakeServer({
  me = LOCAL_ME,
  answer = () => ({ status: 'declined', message: 'No.', warnings: [] }),
  databases = DATABASES,
  title = null, // the chat title sent when a request asks for one
  retailGlossary = [], // the shared database's definitions, as /api/schema/retail returns them
} = {}) {
  const chats = new Map()
  const calls = []
  const listed = databases.map((d) => ({ ...d })) // copies: renames and descriptions stay in this server
  const notes = new Map()
  const choices = new Map() // saved choices by id
  let nextChoice = 1
  const fetch = vi.fn((url, options = {}) => {
    const body = typeof options.body === 'string' ? JSON.parse(options.body) : (options.body ?? null)
    const method = options.method ?? 'GET'
    calls.push({ url, method, body, headers: options.headers ?? {} })
    const chatId = url.startsWith('/api/chats/') ? decodeURIComponent(url.slice('/api/chats/'.length)) : null
    if (url === '/api/me') return json(me)
    if (url === '/api/choices' && method === 'POST') {
      const choice = { id: nextChoice++, ...body, database_name: body.database, applies: true, created_at: '2026-12-01T10:00:00+00:00' }
      choices.set(choice.id, choice)
      return json(choice, 201)
    }
    if (url.startsWith('/api/choices/') && method === 'DELETE') {
      const id = Number(url.slice('/api/choices/'.length))
      if (!choices.delete(id)) return json({ detail: 'No such saved choice.' }, 404)
      return done()
    }
    if (url.startsWith('/api/choices')) return json([...choices.values()])
    if (url === '/api/health') return json(HEALTH)
    if (url === '/api/providers') return json(PROVIDERS)
    if (url === '/api/databases' && method === 'POST') {
      listed.push({ ...UPLOADED })
      return json(UPLOADED, 201)
    }
    if (url === '/api/databases') return json(listed)
    if (url === '/api/databases/connect/test') return json({ version: '8.4.0', tables: 1, warnings: [WRITE_WARNING] })
    if (url === '/api/databases/connect') {
      listed.push({ ...CONNECTED })
      return json({ ...CONNECTED, warnings: [WRITE_WARNING] }, 201)
    }
    if (url === '/api/databases/cn-1/connection') {
      return method === 'PUT' ? json({ ...CONNECTED, warnings: [] }) : json(CONNECTION)
    }
    if (url === '/api/databases/cn-1/refresh') return done()
    if (url === '/api/databases/cn-1/connection/test') return json({ version: '8.4.0', tables: 1, warnings: [] })
    const db = url.match(/^\/api\/databases\/([^/]+)(\/notes(\/draft)?|\/describe)?$/)
    if (db) {
      const [, id, notesPath, draftPath] = db
      if (notesPath === '/describe') {
        // Like the server: the draft's description and examples, keeping definitions already written.
        const current = notes.get(id) ?? EMPTY_NOTES
        const known = new Set(current.glossary.map((g) => g.term.toLowerCase()))
        const described = {
          ...current,
          description: DRAFT.description,
          examples: DRAFT.examples,
          tables: { ...DRAFT.tables, ...current.tables },
          glossary: [...current.glossary, ...DRAFT.glossary.filter((g) => !known.has(g.term.toLowerCase()))],
        }
        notes.set(id, described)
        const entry = listed.find((d) => d.id === id)
        if (entry) Object.assign(entry, { description: described.description, examples: described.examples })
        return json({ ...described, generated: 'model' })
      }
      if (draftPath) return json(DRAFT)
      if (notesPath && method === 'PUT') {
        notes.set(id, body)
        const entry = listed.find((d) => d.id === id)
        if (entry) Object.assign(entry, { description: body.description, examples: body.examples })
        return json(body)
      }
      if (notesPath) return json(notes.get(id) ?? EMPTY_NOTES)
      if (method === 'DELETE') {
        listed.splice(listed.findIndex((d) => d.id === id), 1)
        for (const [chatId, chat] of chats) if (chat.database === id) chats.delete(chatId)
        return done()
      }
      if (method === 'PATCH') {
        const entry = listed.find((d) => d.id === id)
        if (entry) entry.name = body.name
        return json({ ...(entry ?? UPLOADED), name: body.name })
      }
    }
    if (url === '/api/schema/retail') return json({ ...SALES_SCHEMA, name: 'retail', uploaded: false, glossary: retailGlossary })
    if (url === '/api/schema/db-1' || url === '/api/schema/cn-1') {
      const saved = notes.get(url.endsWith('db-1') ? 'db-1' : 'cn-1')
      return json(
        saved
          ? { ...SALES_SCHEMA, description: saved.description, today: saved.today ?? null, currency: saved.currency ?? null, glossary: saved.glossary }
          : SALES_SCHEMA,
      )
    }
    if (url === '/api/account') return json(ACCOUNT)
    if (url === '/api/chats/export') return json([...chats.values()].reverse())
    if (url === '/api/chats' && method === 'DELETE') {
      const deleted = chats.size
      chats.clear()
      return json({ deleted })
    }
    if (url === '/api/chats') {
      return json([...chats.values()].map(({ turns, share_token, ...meta }) => ({ ...meta, shared: Boolean(share_token) })).reverse())
    }
    if (chatId && method === 'PUT') {
      chats.set(chatId, { id: chatId, ...body, updated_at: new Date().toISOString() })
      return done()
    }
    const share = url.match(/^\/api\/chats\/([^/]+)\/share$/)
    if (share) {
      const chat = chats.get(decodeURIComponent(share[1]))
      if (!chat) return json({ detail: 'No such chat.' }, 404)
      if (method === 'DELETE') {
        delete chat.share_token
        return done()
      }
      chat.share_token ??= 'tok123'
      return json({ token: chat.share_token, url: `/shared/${chat.share_token}` })
    }
    const sharedToken = url.match(/^\/api\/shared\/([^/]+)$/)?.[1]
    if (sharedToken) {
      const chat = [...chats.values()].find((c) => c.share_token === sharedToken)
      if (!chat) return json({ detail: 'This link does not work any more.' }, 404)
      return json({ title: chat.title, database: chat.database, turns: chat.turns, updated_at: chat.updated_at })
    }
    if (chatId && method === 'PATCH') {
      if (!chats.has(chatId)) return json({ detail: 'No such chat.' }, 404)
      chats.set(chatId, { ...chats.get(chatId), ...body })
      return done()
    }
    if (chatId && method === 'DELETE') {
      chats.delete(chatId)
      return done()
    }
    if (chatId) return chats.has(chatId) ? json(chats.get(chatId)) : json({ detail: 'No such chat.' }, 404)
    if (url === '/api/ask/stream') {
      // An answer with `later` streams its explanation as a separate event, as the server does.
      // `hold` (a promise) keeps the explanation back until it settles.
      const { later, hold, ...result } = answer(body, options.headers)
      const events = [['result', result]]
      if (later !== undefined) {
        events.push(['step', { step: 'explain', label: 'Explaining the answer' }])
        if (hold) events.push(['wait', hold])
        events.push(['explanation', later])
      }
      if (body.title && title) events.push(['title', { title }])
      return Promise.resolve(sseResponse(events))
    }
    if (url === '/api/feedback') return json({ saved: true, verified_id: 1 })
    if (url === '/api/models') return json({ models: ['gpt-a', 'gpt-b'], suggested: 'gpt-b' })
    if (url === '/api/refine') {
      return json({
        question: 'Which orders should count?',
        options: [
          { label: 'Include cancelled orders', description: 'Count every order.' },
          { label: 'Only delivered orders', description: '' },
        ],
      })
    }
    if (url === '/api/follow-ups') return json({ questions: ['Revenue by month?', 'Revenue by channel?'] })
    return json({ detail: 'not found' }, 404)
  })
  return { fetch, calls, chats, notes, choices }
}
