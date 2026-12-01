import { expect, it } from 'vitest'

import { highlightSql } from './sql.js'

const kinds = (sql) => highlightSql(sql).filter((t) => t.kind !== 'plain').map((t) => [t.kind, t.text])

it('marks keywords, functions, text, numbers and comments', () => {
  const sql = "SELECT name, COUNT(*) AS n -- per city\nFROM customers WHERE city = 'Leeds' AND age > 30"
  expect(kinds(sql)).toEqual([
    ['keyword', 'SELECT'],
    ['function', 'COUNT'],
    ['keyword', 'AS'],
    ['comment', '-- per city'],
    ['keyword', 'FROM'],
    ['keyword', 'WHERE'],
    ['string', "'Leeds'"],
    ['keyword', 'AND'],
    ['number', '30'],
  ])
})

it('keeps every character, in order', () => {
  const sql = "select strftime('%Y', d) as \"year\" from t /* note */ where x <> 'it''s'"
  expect(highlightSql(sql).map((t) => t.text).join('')).toBe(sql)
  expect(kinds(sql)).toContainEqual(['string', "'it''s'"])
  expect(kinds(sql)).toContainEqual(['comment', '/* note */'])
  expect(kinds(sql)).toContainEqual(['identifier', '"year"'])
})
