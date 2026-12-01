import { afterEach, expect, it } from 'vitest'

import {
  branchTurns,
  buildHistory,
  chatTitle,
  forSaving,
  groupChatsByDate,
  newVersion,
  loadMemory,
  saveMemory,
  STORED_ROWS,
  switchVersion,
  takeLegacyChats,
} from './chats.js'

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
  // The unanswered clarifying question is included: a reply typed in the box may answer it.
  expect(history.map((h) => h.question)).toEqual(['first', 'second, in full (net revenue)', 'asked back'])
  expect(history[0]).toEqual({
    question: 'first',
    sql: "SELECT 'first'",
    columns: ['n'],
    rows: [[1], [2], [3]],
    row_count: 4,
    summary: 'About first',
    assumptions: [],
    clarifications: [],
    asked: '',
  })
  expect(history[1].clarifications).toEqual(['net revenue'])
  // Choices an answer carried over from an earlier one are kept for the next follow-up.
  const carried = { ...answered('and in 2026?', { clarifications: ['gross revenue'] }), clarifications: [] }
  expect(buildHistory([carried], 5)[0].clarifications).toEqual(['gross revenue'])
  expect(buildHistory(turns, 1).map((h) => h.question)).toEqual(['asked back'])
  expect(buildHistory(turns, 0)).toEqual([])
})

it('prepares chats for saving: trimmed results, no progress, no unfinished questions', () => {
  const big = answered('big', { rows: Array.from({ length: 500 }, (_, i) => [i]) })
  const saved = forSaving({
    id: 'c',
    database: 'retail',
    turns: [{ ...big, steps: [{ step: 'retrieve' }] }, { question: 'q', clarifications: [], status: 'loading' }],
  })
  expect(saved.title).toBe('big')
  expect(saved.turns[0].response.rows).toHaveLength(STORED_ROWS)
  expect(saved.turns[0].response.truncated).toBe(true)
  expect(saved.turns[0].steps).toBeUndefined()
  expect(saved.turns[1].status).toBe('stopped') // reopens as "Stopped" with Try again
  expect(saved.turns[1].error).toBeUndefined()
  expect(chatTitle({ turns: [] })).toBe('New chat')
})

it('hands over chats saved in the browser once', () => {
  localStorage.setItem('querymind.chats', JSON.stringify([{ id: 'a', turns: [answered('q')] }, { id: 'b', turns: [] }]))
  expect(takeLegacyChats().map((c) => c.id)).toEqual(['a'])
  expect(takeLegacyChats()).toEqual([])
})

it('remembers the memory setting, or none to follow the recommendation', () => {
  expect(loadMemory()).toBeNull()
  saveMemory(0)
  expect(loadMemory()).toBe(0)
  saveMemory(null)
  expect(loadMemory()).toBeNull()
})

it('sends the assumptions behind answers, and explanations as text', () => {
  const turns = [
    answered('profit', { explanation: { summary: 'Jacket.', assumptions: ['Refunds are not subtracted.'] } }),
    { question: 'refunds?', clarifications: [], status: 'explained', response: { message: 'No, refunds were not used.' } },
  ]
  const [first, second] = buildHistory(turns, 5)
  expect(first.assumptions).toEqual(['Refunds are not subtracted.'])
  expect(second).toMatchObject({ question: 'refunds?', sql: null, summary: 'No, refunds were not used.' })
})

it('sends a clarifying question that was not answered with an option', () => {
  const turns = [
    {
      question: 'Top product in 2025 and 2026?',
      clarifications: [],
      status: 'clarify',
      response: { clarification: { question: 'Combined, or for each year separately?', options: [] } },
    },
  ]
  expect(buildHistory(turns, 5)).toEqual([
    {
      question: 'Top product in 2025 and 2026?',
      sql: null,
      columns: [],
      rows: [],
      row_count: 0,
      summary: '',
      assumptions: [],
      clarifications: [],
      asked: 'Combined, or for each year separately?',
    },
  ])
})

it('groups chats by how recently they were used, newest first', () => {
  const now = new Date(2026, 11, 1, 10, 0) // 1 December 2026, 10:00 local time
  const at = (days, hour = 9) => new Date(2026, 11, 1 - days, hour).toISOString()
  const chats = [
    { id: 'old', updated_at: at(90) },
    { id: 'late-yesterday', updated_at: at(1, 23) },
    { id: 'today', updated_at: at(0, 8) },
    { id: 'week', updated_at: at(5) },
    { id: 'month', updated_at: at(20) },
    { id: 'undated' },
  ]
  const groups = groupChatsByDate(chats, now)
  expect(groups.map((g) => [g.label, g.chats.map((c) => c.id)])).toEqual([
    ['Today', ['today']],
    ['Yesterday', ['late-yesterday']],
    ['Previous 7 days', ['week']],
    ['Previous 30 days', ['month']],
    ['Older', ['old', 'undated']],
  ])
  expect(groupChatsByDate([], now)).toEqual([])
})

it('puts pinned chats first, newest first, whatever their date', () => {
  const now = new Date(2026, 11, 1, 10, 0)
  const at = (days) => new Date(2026, 11, 1 - days, 9).toISOString()
  const chats = [
    { id: 'today', updated_at: at(0) },
    { id: 'pinned-old', updated_at: at(60), pinned: true },
    { id: 'pinned-new', updated_at: at(2), pinned: true },
  ]
  expect(groupChatsByDate(chats, now).map((g) => [g.label, g.chats.map((c) => c.id)])).toEqual([
    ['Pinned', ['pinned-new', 'pinned-old']],
    ['Today', ['today']],
  ])
})

it('saves a chat under its own title, or its first question when it has none', () => {
  const turns = [{ id: 't', question: 'How many orders were cancelled?', clarifications: [], status: 'declined' }]
  expect(forSaving({ id: 'c', database: 'retail', title: 'Cancelled orders', turns }).title).toBe('Cancelled orders')
  expect(forSaving({ id: 'c', database: 'retail', turns }).title).toBe('How many orders were cancelled?')
})

const turn = (id, question) => ({ id, question, clarifications: [], status: 'answered', response: { sql: id } })

it('keeps an edited question and everything after it as an earlier version', () => {
  const turns = [turn('a', 'Revenue?'), turn('b', 'By month?'), turn('c', 'And 2026?')]
  const edited = newVersion(turns, 1, { ...turn('b2', 'By week?'), status: 'loading' })
  expect(edited.map((t) => t.id)).toEqual(['a', 'b2']) // the new version starts with nothing after it
  expect(edited[1]).toMatchObject({ versionIndex: 1 })
  expect(edited[1].versions).toHaveLength(2)

  // Back to version 1: its answer and the turns after it return.
  const back = switchVersion(edited, 1, 0)
  expect(back.map((t) => t.id)).toEqual(['a', 'b', 'c'])
  expect(back[1].versionIndex).toBe(0)
  expect(back[1].question).toBe('By month?')
  // ...and forward again, without losing anything.
  const again = switchVersion(back, 1, 1)
  expect(again.map((t) => t.id)).toEqual(['a', 'b2'])

  // A third version keeps both earlier ones.
  const third = newVersion(again, 1, turn('b3', 'By day?'))
  expect(third[1].versions).toHaveLength(3)
  expect(switchVersion(third, 1, 0).map((t) => t.id)).toEqual(['a', 'b', 'c'])
})

it('branches a chat up to a question, without its versions', () => {
  const turns = newVersion([turn('a', 'Revenue?'), turn('b', 'By month?')], 1, turn('b2', 'By week?'))
  const branched = branchTurns([...turns, turn('c', 'And 2026?')], 1)
  expect(branched.map((t) => t.question)).toEqual(['Revenue?', 'By week?'])
  expect(branched[1].versions).toBeUndefined()
  expect(branched[1].id).not.toBe('b2') // its own copies, so the chats stay apart
})

it('trims stored rows inside earlier versions too', () => {
  const big = { ...turn('b', 'By month?'), response: { rows: Array.from({ length: 500 }, (_, i) => [i]) } }
  const turns = newVersion([turn('a', 'Revenue?'), big], 1, turn('b2', 'By week?'))
  const saved = forSaving({ id: 'c', database: 'retail', turns })
  expect(saved.turns[1].versions[0].turn.response.rows).toHaveLength(STORED_ROWS)
})
