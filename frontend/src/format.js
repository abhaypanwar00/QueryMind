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
export function columnFormatter(values) {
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
