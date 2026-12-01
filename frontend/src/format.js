// Formatting helpers shared by the table, the metric and the chart.

const integer = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 })
const decimal = new Intl.NumberFormat('en-US', { maximumFractionDigits: 2 })
const small = new Intl.NumberFormat('en-US', { maximumSignificantDigits: 3 })

export function formatValue(value) {
  if (value === null || value === undefined) return '—'
  if (typeof value === 'number') {
    if (Number.isInteger(value)) return integer.format(value)
    return Math.abs(value) < 1 ? small.format(value) : decimal.format(value)
  }
  return String(value)
}

export const isNumber = (value) => typeof value === 'number' && Number.isFinite(value)

const twoPlaces = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

// A formatter for one column: amounts with decimals all show two places ("170,473.40" next to
// "88,039.67"), while whole numbers, small fractions and text keep the usual format.
// Columns whose numbers are labels, not amounts: shown as they are ("11508", "2025", not "11,508").
const PLAIN = /(^|[_\s])(id|year|code|zip|zipcode|postcode)$/i

export function columnFormatter(values, name = '') {
  if (PLAIN.test(name)) return (value) => (isNumber(value) ? String(value) : formatValue(value))
  const numbers = values.filter(isNumber)
  const amounts = numbers.some((v) => !Number.isInteger(v)) && numbers.some((v) => Math.abs(v) >= 1)
  return (value) => (amounts && isNumber(value) ? twoPlaces.format(value) : formatValue(value))
}

const PROVIDERS = { google_genai: 'Google', groq: 'Groq', openai: 'OpenAI', anthropic: 'Anthropic' }
const UPPERCASE = new Set(['gpt', 'oss'])

// "google_genai:gemini-3.5-flash-lite" -> "Gemini 3.5 Flash Lite (Google)"
export function modelName(spec) {
  if (!spec) return ''
  const [provider, ...rest] = spec.split(':')
  if (!rest.length || !PROVIDERS[provider]) return spec
  const words = rest.join(':').split('/').pop().split('-')
  const name = words.map((w) => (UPPERCASE.has(w) ? w.toUpperCase() : w.charAt(0).toUpperCase() + w.slice(1)))
  return `${name.join(' ')} (${PROVIDERS[provider]})`
}

// Recharts wants one object per row: [{channel: 'web', orders: 3}, ...]
export function chartRows(columns, rows) {
  return rows.map((row) => Object.fromEntries(columns.map((column, i) => [column, row[i]])))
}

// Sort order for table cells: numbers numerically, text alphabetically, empty values last.
export function compareValues(a, b) {
  const aEmpty = a === null || a === undefined
  const bEmpty = b === null || b === undefined
  if (aEmpty || bEmpty) return aEmpty === bEmpty ? 0 : aEmpty ? 1 : -1
  if (isNumber(a) && isNumber(b)) return a - b
  return String(a).localeCompare(String(b), undefined, { numeric: true })
}

const WORDS = { id: 'ID', pct: '%', percent: '%', avg: 'average', qty: 'quantity', num: 'number', aov: 'AOV' }

// A column name in plain words: "net_revenue" -> "Net revenue", "COUNT(*)" -> "Count",
// "SUM(amount)" -> "Sum of amount", "mom_growth_pct" -> "Mom growth %".
export function columnLabel(name) {
  if (!name) return ''
  const call = name.match(/^\s*(\w+)\s*\(\s*(.*?)\s*\)\s*$/)
  if (call) {
    const [, fn, arg] = call
    const inner = arg === '*' || arg === '' ? '' : ` of ${columnLabel(arg.replace(/^.*\./, '')).toLowerCase()}`
    return `${fn.charAt(0).toUpperCase()}${fn.slice(1).toLowerCase()}${inner}`
  }
  const words = name
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .split(/[\s_\-.]+/)
    .filter(Boolean)
    .map((word) => WORDS[word.toLowerCase()] ?? word.toLowerCase())
  const text = words.join(' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

// "A", "A and B", "A, B and C", "A, B, C and 2 more".
function listed(labels) {
  const shown = labels.length > 4 ? [...labels.slice(0, 3), `${labels.length - 3} more`] : labels
  return shown.length === 1 ? shown[0] : `${shown.slice(0, -1).join(', ')} and ${shown.at(-1)}`
}

// A name for a result from its columns, for answers without a written title: the numbers, by what
// they are grouped by ("Orders by sales channel"). ID columns count as groupings, not numbers.
export function columnTitle(columns, rows) {
  if (!columns.length) return ''
  const measure = columns.map(
    (name, i) => !/(^|[_\s])id$/i.test(name) && rows.some((row) => isNumber(row[i])),
  )
  const label = (name, first) => {
    const text = columnLabel(name)
    return first ? text : text.charAt(0).toLowerCase() + text.slice(1)
  }
  const measures = columns.filter((_, i) => measure[i])
  const groups = columns.filter((_, i) => !measure[i])
  if (!measures.length || !groups.length) return listed(columns.map((name, i) => label(name, i === 0)))
  return `${listed(measures.map((name, i) => label(name, i === 0)))} by ${listed(groups.map((name) => label(name, false)))}`
}
