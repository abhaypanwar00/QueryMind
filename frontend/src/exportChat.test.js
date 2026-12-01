import { expect, it } from 'vitest'

import { chatFileName, chatMarkdown } from './exportChat.js'

const answered = {
  question: 'Orders by channel in 2025?',
  clarifications: ['Only delivered orders'],
  status: 'answered',
  response: {
    status: 'answered',
    sql: 'SELECT channel, COUNT(*) AS orders FROM orders GROUP BY channel',
    columns: ['sales_channel', 'orders'],
    rows: [['web', 4773], ['mobile|app', 3415]],
    row_count: 2,
    truncated: false,
    explanation: { title: 'Orders by sales channel', summary: 'Web led with 4,773 orders.', steps: [], assumptions: ['2025 means the calendar year.'] },
  },
}

it('writes a chat as Markdown: each question, its summary, table, assumptions and query', () => {
  const declined = { question: 'Salaries?', clarifications: [], status: 'declined', response: { status: 'declined', message: 'There is no salary data.' } }
  const text = chatMarkdown({ title: 'Channels', turns: [answered, declined] }, { database: 'retail', date: new Date('2026-12-01T10:00:00Z') })
  expect(text).toBe(`# Channels

retail · 1 December 2026

## Orders by channel in 2025?

*Chose: Only delivered orders*

Web led with 4,773 orders.

**Orders by sales channel**

| Sales channel | Orders |
| --- | ---: |
| web | 4,773 |
| mobile\\|app | 3,415 |

Assumptions:
- 2025 means the calendar year.

\`\`\`sql
SELECT channel, COUNT(*) AS orders FROM orders GROUP BY channel
\`\`\`

## Salaries?

I can't answer this: There is no salary data.
`)
})

it('says when only the first rows were kept', () => {
  const big = { ...answered, response: { ...answered.response, row_count: 1240, truncated: true, total_rows: 1240 } }
  expect(chatMarkdown({ title: 'Big', turns: [big] }, { database: 'retail', date: new Date() })).toContain('*First 2 of 1,240 rows.*')
})

it('names the file after the chat', () => {
  expect(chatFileName('Revenue by month, 2025!')).toBe('revenue-by-month-2025.md')
  expect(chatFileName('')).toBe('querymind-chat.md')
})
