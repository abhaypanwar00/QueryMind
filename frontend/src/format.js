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
