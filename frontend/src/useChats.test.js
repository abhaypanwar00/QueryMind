import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { removeChat, saveChat } from './api.js'
import { useChats } from './useChats.js'

vi.mock('./api.js', () => ({
  saveChat: vi.fn(() => Promise.resolve()),
  updateChat: vi.fn(() => Promise.resolve()),
  removeChat: vi.fn(() => Promise.resolve()),
  removeAllChats: vi.fn(() => Promise.resolve()),
}))

const turn = { id: 't1', question: 'How many orders?', database: 'retail', clarifications: [], status: 'answered' }

beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  vi.useRealTimers()
  vi.clearAllMocks()
})

it('saves a changed chat shortly after it changes, then lists it as saved', async () => {
  const { result } = renderHook(() => useChats(() => {}))
  act(() => result.current.addChat({ id: 'c1', database: 'retail', title: 'Orders', turns: [turn] }))
  expect(saveChat).not.toHaveBeenCalled()
  await act(() => vi.advanceTimersByTimeAsync(700))
  expect(saveChat).toHaveBeenCalledTimes(1)
  expect(saveChat.mock.calls[0][0]).toMatchObject({ id: 'c1', database: 'retail', title: 'Orders' })
  expect(result.current.isSaved('c1')).toBe(true)
})

it('does not save a chat without questions', async () => {
  const { result } = renderHook(() => useChats(() => {}))
  act(() => result.current.addChat({ id: 'c1', database: 'retail', title: 'New chat', turns: [] }))
  await act(() => vi.advanceTimersByTimeAsync(700))
  expect(saveChat).not.toHaveBeenCalled()
})

it('lists chats started here before the saved ones', () => {
  const { result } = renderHook(() => useChats(() => {}))
  act(() => {
    result.current.setIndex([{ id: 'old', database: 'retail', title: 'Older chat', pinned: false }])
    result.current.addChat({ id: 'new', database: 'retail', title: 'Just started', turns: [turn] })
  })
  expect(result.current.chats.map((c) => c.id)).toEqual(['new', 'old'])
})

it('drops the chats about a deleted database and returns their ids', () => {
  const { result } = renderHook(() => useChats(() => {}))
  act(() => {
    result.current.setIndex([
      { id: 'a', database: 'db-1', title: 'A' },
      { id: 'b', database: 'retail', title: 'B' },
    ])
    result.current.remember({ id: 'c', database: 'db-1', title: 'C', turns: [turn] })
  })
  let gone
  act(() => {
    gone = result.current.dropChatsFor('db-1')
  })
  expect([...gone].sort()).toEqual(['a', 'c'])
  expect(result.current.chats.map((c) => c.id)).toEqual(['b'])
})

it('reports a chat the server would not delete, and keeps it', async () => {
  removeChat.mockRejectedValueOnce(new Error('Server down'))
  const problems = []
  const { result } = renderHook(() => useChats((message) => problems.push(message)))
  act(() => result.current.setIndex([{ id: 'a', database: 'retail', title: 'A' }]))
  let removed
  await act(async () => {
    removed = await result.current.forget('a')
  })
  expect(removed).toBe(false)
  expect(problems).toEqual(['Server down'])
  expect(result.current.isSaved('a')).toBe(true)
})
