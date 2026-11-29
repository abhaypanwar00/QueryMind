import { afterEach, expect, it } from 'vitest'

import { buildHistory, chatTitle, loadChats, loadMemory, MAX_CHATS, saveChats, saveMemory, STORED_ROWS } from './chats.js'

afterEach(() => localStorage.clear())

const answered = (question, extra = {}) => ({
  question,
  clarifications: [],
  status: 'answered',
  response: {
    sql: `SELECT '${question}'`,
    columns: ['n'],
    rows: [[1], [2], [3], [4]],
    row_count: 4,
    explanation: { summary: `About ${question}` },
    ...extra,
  },
})

it('builds history from the last finished questions, as QueryMind understood them', () => {
  const turns = [
    answered('first'),
    { ...answered('second', { interpreted_question: 'second, in full' }), clarifications: ['net revenue'] },
    { question: 'pending', clarifications: [], status: 'loading' },
    { question: 'asked back', clarifications: [], status: 'clarify', response: {} },
  ]
  const history = buildHistory(turns, 5)
  expect(history.map((h) => h.question)).toEqual(['first', 'second, in full (net revenue)'])
  expect(history[0]).toEqual({
    question: 'first',
    sql: "SELECT 'first'",
    columns: ['n'],
    rows: [[1], [2], [3]],
    row_count: 4,
    summary: 'About first',
  })
  expect(buildHistory(turns, 1).map((h) => h.question)).toEqual(['second, in full (net revenue)'])
  expect(buildHistory(turns, 0)).toEqual([])
})

it('saves chats newest first, trims large results and drops empty chats', () => {
  const big = answered('big', { rows: Array.from({ length: 500 }, (_, i) => [i]) })
  saveChats([
    { id: 'old', database: 'retail', updatedAt: 1, turns: [answered('old')] },
    { id: 'new', database: 'retail', updatedAt: 2, turns: [{ ...big, steps: [{ step: 'retrieve' }] }] },
    { id: 'empty', database: 'retail', updatedAt: 3, turns: [] },
  ])
  const chats = loadChats()
  expect(chats.map((c) => c.id)).toEqual(['new', 'old'])
  expect(chats[0].turns[0].response.rows).toHaveLength(STORED_ROWS)
  expect(chats[0].turns[0].response.truncated).toBe(true)
  expect(chats[0].turns[0].steps).toBeUndefined()
  expect(chatTitle(chats[1])).toBe('old')
})

it('keeps at most MAX_CHATS chats and marks interrupted questions', () => {
  const many = Array.from({ length: MAX_CHATS + 5 }, (_, i) => ({
    id: `c${i}`,
    database: 'retail',
    updatedAt: i,
    turns: [{ question: 'q', clarifications: [], status: 'loading' }],
  }))
  saveChats(many)
  const chats = loadChats()
  expect(chats).toHaveLength(MAX_CHATS)
  expect(chats[0].turns[0].status).toBe('error')
})

it('remembers the memory setting, or none to follow the recommendation', () => {
  expect(loadMemory()).toBeNull()
  saveMemory(0)
  expect(loadMemory()).toBe(0)
  saveMemory(null)
  expect(loadMemory()).toBeNull()
})
