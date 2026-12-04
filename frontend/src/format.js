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

// Money columns, by name: "revenue", "unit_price", "avg_order_value", "SUM(amount)". A name whose last
// word is a count, share or rating is not money ("revenue_pct", "refund_count", "avg_rating").
const MONEY = new Set(
  'revenue sales amount price cost costs spend spent profit income earnings paid payment payments refund refunds fee fees shipping salary wage wages budget value margin turnover gmv aov'.split(' '),
)
const NOT_MONEY = new Set(
  'count qty quantity units orders customers items number num pct percent percentage rate share ratio rating score days id rank'.split(' '),
)
const nameWords = (name) =>
  String(name ?? '')
    .replace(/([a-z])([A-Z])/g, '$1 $2')
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter((word) => word && !/^\d+$/.test(word))
// Percentages, by name: a last word of pct, percent or percentage, or of share or rate when some
// value is above 1 (a rate from 0 to 1 is a fraction, not a percentage).
export function isPercent(name, values = []) {
  const last = nameWords(name).at(-1)
  if (['pct', 'percent', 'percentage'].includes(last)) return true
  return ['share', 'rate'].includes(last) && values.some((v) => isNumber(v) && Math.abs(v) > 1)
}

export function isMoney(name) {
  const words = nameWords(name)
  return words.some((word) => MONEY.has(word)) && !NOT_MONEY.has(words.at(-1))
}

// Intl's currency format, or null when `currency` is not a code it knows.
function moneyFormat(currency, options) {
  if (!currency) return null
  try {
    return new Intl.NumberFormat('en-US', { style: 'currency', currency, ...options })
  } catch {
    return null
  }
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const YEAR_MONTH = /^(\d{4})-(0[1-9]|1[0-2])$/
const MONTH_NAME = /(^|[_\s])month$/i

// Month names for a column whose every value is a month: "2025-11" -> "Nov 2025", and 1-12 or
// "01"-"12" in a column named "month" -> "Jan"-"Dec". Null for any other column.
export function monthFormatter(values, name = '') {
  const present = values.filter((v) => v !== null && v !== undefined)
  if (!present.length) return null
  const show = (label) => (value) => (value === null || value === undefined ? '—' : label(value))
  if (present.every((v) => typeof v === 'string' && YEAR_MONTH.test(v))) {
    return show((value) => {
      const [, year, month] = String(value).match(YEAR_MONTH) ?? []
      return year ? `${MONTHS[Number(month) - 1]} ${year}` : String(value)
    })
  }
  const number = (v) => (typeof v === 'string' && /^\d{1,2}$/.test(v) ? Number(v) : v)
  if (MONTH_NAME.test(name) && present.every((v) => Number.isInteger(number(v)) && number(v) >= 1 && number(v) <= 12)) {
    return show((value) => MONTHS[number(value) - 1] ?? String(value))
  }
  return null
}

// `currency` (an ISO code such as "INR"), when the database has one, is shown on money columns.
export function columnFormatter(values, name = '', currency = null) {
  const months = monthFormatter(values, name)
  if (months) return months
  if (PLAIN.test(name)) return (value) => (isNumber(value) ? String(value) : formatValue(value))
  const numbers = values.filter(isNumber)
  const amounts = numbers.some((v) => !Number.isInteger(v)) && numbers.some((v) => Math.abs(v) >= 1)
  const places = amounts ? 2 : 0
  const money = isMoney(name) && moneyFormat(currency, { minimumFractionDigits: places, maximumFractionDigits: places })
  if (money) return (value) => (isNumber(value) ? money.format(value) : formatValue(value))
  const plain = (value) => (amounts && isNumber(value) ? twoPlaces.format(value) : formatValue(value))
  if (isPercent(name, numbers)) return (value) => (isNumber(value) ? `${plain(value)}%` : plain(value))
  return plain
}

// "₹" for "INR", as Intl writes it; the code itself when Intl has no symbol for it, or "" when it
// is not a currency code.
export function currencySymbol(code) {
  const parts = moneyFormat(code)?.formatToParts(0) ?? []
  return parts.find((part) => part.type === 'currency')?.value ?? ''
}

// Labels for a chart's value axis: short money ("₹1.6M") when every measure is money, "30%" when every
// one is a percentage, else numbers. `values` holds each measure's values.
export function axisFormatter(measures, currency = null, values = []) {
  const money = measures.length && measures.every(isMoney) && moneyFormat(currency, { notation: 'compact', maximumFractionDigits: 1 })
  if (money) return (value) => (isNumber(value) ? money.format(value) : formatValue(value))
  if (measures.length && measures.every((name, i) => isPercent(name, values[i] ?? []))) {
    return (value) => (isNumber(value) ? `${formatValue(value)}%` : formatValue(value))
  }
  return formatValue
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
