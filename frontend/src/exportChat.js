import { columnFormatter, columnLabel, columnTitle, isNumber } from './format.js'

const cell = (text) => String(text).replace(/\|/g, '\\|').replace(/\s*\n\s*/g, ' ')

// A result as a Markdown table, numbers right-aligned and formatted as in the app.
function markdownTable(columns, rows) {
  const formats = columns.map((name, i) => columnFormatter(rows.map((row) => row[i]), name))
  const numeric = columns.map((_, i) => rows.some((row) => isNumber(row[i])))
  return [
    `| ${columns.map((c) => cell(columnLabel(c))).join(' | ')} |`,
    `| ${numeric.map((n) => (n ? '---:' : '---')).join(' | ')} |`,
    ...rows.map((row) => `| ${row.map((value, i) => cell(formats[i](value))).join(' | ')} |`),
  ].join('\n')
}

// What QueryMind said about one question, as Markdown blocks.
function replyBlocks(turn) {
  const { response } = turn
  switch (turn.status) {
    case 'answered': {
      const { explanation, columns, rows } = response
      const blocks = []
      if (explanation?.summary) blocks.push(explanation.summary)
      if (columns?.length) {
        blocks.push(`**${explanation?.title || columnTitle(columns, rows) || 'Result'}**`)
        blocks.push(markdownTable(columns, rows))
        if (response.truncated || response.row_count > rows.length) {
          const total = response.total_rows ?? response.row_count
          blocks.push(`*First ${rows.length.toLocaleString('en-US')} of ${total.toLocaleString('en-US')} rows.*`)
        }
      }
      if (explanation?.assumptions?.length) {
        blocks.push(['Assumptions:', ...explanation.assumptions.map((a) => `- ${a}`)].join('\n'))
      }
      if (response.sql) blocks.push(['```sql', response.sql.trim(), '```'].join('\n'))
      return blocks
    }
    case 'clarify':
      return [`QueryMind asked: ${response.clarification.question}`]
    case 'declined':
      return [`I can't answer this: ${response.message}`]
    case 'explained':
      return [response.message]
    case 'stopped':
      return ['*Stopped before an answer.*']
    case 'error':
      return [`*No answer: ${turn.error}*`]
    default:
      return []
  }
}

// A whole chat as a Markdown document: its title, the database and date, then each question with
// the choices made, the summary, the result table, the assumptions and the query.
export function chatMarkdown(chat, { database, date = new Date() }) {
  const day = date.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
  const blocks = [`# ${chat.title || 'Chat'}`, `${database} · ${day}`]
  for (const turn of chat.turns) {
    blocks.push(`## ${turn.question}`)
    if (turn.clarifications?.length) blocks.push(`*Chose: ${turn.clarifications.join('; ')}*`)
    blocks.push(...replyBlocks(turn))
  }
  return `${blocks.join('\n\n')}\n`
}

// Many chats as one Markdown document, each dated by its last change and separated by a rule.
// `databaseName(id)` gives a database's name.
export function chatsMarkdown(chats, databaseName) {
  return chats
    .map((chat) => chatMarkdown(chat, { database: databaseName(chat.database), date: new Date(chat.updated_at ?? Date.now()) }))
    .join('\n---\n\n')
}

// "Revenue by month, 2025" -> "revenue-by-month-2025.md".
export function chatFileName(title) {
  const slug = (title ?? '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 80)
  return `${slug || 'querymind-chat'}.md`
}
