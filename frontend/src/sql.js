// A small SQL highlighter for the "How this was answered" card: splits a query into pieces marked
// keyword, function, string, number, identifier ("quoted name"), comment or plain. Joining the
// pieces gives back the query exactly.

const KEYWORDS = new Set(
  `select from where and or not in is null as on join left right inner outer full cross group by order
  having limit offset distinct case when then else end union all exists between like with asc desc
  over partition window filter cast true false using natural except intersect values insert update
  delete set into create table view interval`
    .split(/\s+/)
    .filter(Boolean),
)

const TOKEN =
  /(--[^\n]*|\/\*[\s\S]*?\*\/)|('(?:[^']|'')*')|("(?:[^"]|"")*"|`[^`]*`|\[[^\]]*\])|(\b\d+(?:\.\d+)?\b)|([A-Za-z_]\w*)(?=\s*\()|([A-Za-z_]\w*)/g

export function highlightSql(sql) {
  const tokens = []
  let last = 0
  const push = (kind, text) => {
    if (!text) return
    const previous = tokens.at(-1)
    if (kind === 'plain' && previous?.kind === 'plain') previous.text += text
    else tokens.push({ kind, text })
  }
  for (const match of sql.matchAll(TOKEN)) {
    push('plain', sql.slice(last, match.index))
    const [text, comment, string, quoted, number, called, word] = match
    if (comment) push('comment', text)
    else if (string) push('string', text)
    else if (quoted) push('identifier', text)
    else if (number) push('number', text)
    else if (KEYWORDS.has((called ?? word).toLowerCase())) push('keyword', text)
    else if (called) push('function', text)
    else push('plain', text)
    last = match.index + text.length
  }
  push('plain', sql.slice(last))
  return tokens
}
