import { afterEach, expect, it } from 'vitest'

import { loadRecent, orderByRecent, rememberDatabase } from './recent.js'

afterEach(() => localStorage.clear())

const db = (id) => ({ id, name: id })

it('remembers the databases used last, newest first, in this browser', () => {
  expect(loadRecent()).toEqual([])
  rememberDatabase('a')
  rememberDatabase('b')
  expect(rememberDatabase('a')).toEqual(['a', 'b'])
  expect(loadRecent()).toEqual(['a', 'b'])
  localStorage.setItem('querymind.recentDatabases', 'not json')
  expect(loadRecent()).toEqual([])
})

it('orders databases by last use, then by their latest chat, then as listed', () => {
  const databases = ['retail', 'sales', 'shop', 'hr', 'old'].map(db)
  const chats = [
    { database: 'shop', updated_at: '2026-11-30T10:00:00Z' },
    { database: 'hr', updated_at: '2026-12-01T09:00:00Z' },
    { database: 'gone', updated_at: '2026-12-01T10:00:00Z' }, // a deleted database is ignored
  ]
  const order = orderByRecent(databases, ['sales'], chats).map((d) => d.id)
  expect(order).toEqual(['sales', 'hr', 'shop', 'retail', 'old'])
  expect(orderByRecent(databases, ['missing', 'old'], []).map((d) => d.id)[0]).toBe('old')
})
