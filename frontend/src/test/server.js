import { vi } from 'vitest'

import { json, sseResponse } from './sse.js'

export const DATABASES = [{ name: 'retail', description: 'A store.', tables: 7, examples: ['How many orders?'] }]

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

// A fake QueryMind server: keeps chats in memory and answers questions with `answer(body)`.
export function fakeServer({ me = LOCAL_ME, answer = () => ({ status: 'declined', message: 'No.', warnings: [] }) } = {}) {
  const chats = new Map()
  const calls = []
  const fetch = vi.fn((url, options = {}) => {
    const body = options.body ? JSON.parse(options.body) : null
    const method = options.method ?? 'GET'
    calls.push({ url, method, body, headers: options.headers ?? {} })
    const chatId = url.startsWith('/api/chats/') ? decodeURIComponent(url.slice('/api/chats/'.length)) : null
    if (url === '/api/me') return json(me)
    if (url === '/api/health') return json(HEALTH)
    if (url === '/api/providers') return json(PROVIDERS)
    if (url === '/api/databases') return json(DATABASES)
    if (url === '/api/chats') {
      return json([...chats.values()].map(({ turns, ...meta }) => meta).reverse())
    }
    if (chatId && method === 'PUT') {
      chats.set(chatId, { id: chatId, ...body, updated_at: new Date().toISOString() })
      return Promise.resolve({ ok: true, status: 204, json: () => Promise.resolve(null) })
    }
    if (chatId && method === 'DELETE') {
      chats.delete(chatId)
      return Promise.resolve({ ok: true, status: 204, json: () => Promise.resolve(null) })
    }
    if (chatId) return chats.has(chatId) ? json(chats.get(chatId)) : json({ detail: 'No such chat.' }, 404)
    if (url === '/api/ask/stream') return Promise.resolve(sseResponse([['result', answer(body, options.headers)]]))
    if (url === '/api/feedback') return json({ saved: true, verified_id: 1 })
    if (url === '/api/models') return json({ models: ['gpt-a', 'gpt-b'], suggested: 'gpt-b' })
    return json({ detail: 'not found' }, 404)
  })
  return { fetch, calls, chats }
}
