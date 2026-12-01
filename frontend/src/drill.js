import { columnLabel, formatValue, isNumber } from './format.js'

const isId = (name) => /(^|[_\s])id$/i.test(name)
const PERIOD_NAME = /date|month|year|week|day|quarter|period|time/i
const PERIOD_VALUE = /^\d{4}(-\d{2}){0,2}$|^\d{4}-?Q[1-4]$/i

const lower = (text) => text.charAt(0).toLowerCase() + text.slice(1)

// What a click on a chart part or table row picked: its value (a name, a channel, a month), the
// measure shown for it and that amount, and whether the value is a period of time. Null when there
// is nothing to drill into (a single number, or no number at all).
export function drillTarget(columns, row, chart) {
  if (!row || columns.length < 2 || chart?.type === 'metric') return null
  const at = (name) => columns.indexOf(name)
  const measureName =
    chart?.y?.find((name) => at(name) >= 0) ?? columns.find((name, i) => !isId(name) && isNumber(row[i]))
  if (!measureName) return null
  const text = columns.find((name, i) => name !== measureName && typeof row[i] === 'string' && row[i].trim())
  const valueName =
    (chart?.x && chart.x !== measureName && at(chart.x) >= 0 && typeof row[at(chart.x)] === 'string' ? chart.x : null) ??
    text ??
    columns.find((name) => name !== measureName)
  const value = row[at(valueName)]
  if (value === null || value === undefined || value === '') return null
  return {
    value: String(value),
    measure: lower(columnLabel(measureName)),
    amount: formatValue(row[at(measureName)]),
    period: PERIOD_NAME.test(valueName) || PERIOD_VALUE.test(String(value)),
  }
}

// Three questions to ask next about what was picked: how it changed (or how a period compares with
// the one before), what made it up, and the records behind it. Asked in the same chat, so the
// earlier answer gives them their context.
export function drillQuestions({ value, measure, period }) {
  if (period) {
    return [
      `What made up ${measure} in ${value}?`,
      `How did ${measure} in ${value} compare with the period before?`,
      `Show the records behind ${measure} in ${value}`,
    ]
  }
  return [
    `How did ${measure} for ${value} change month by month?`,
    `What made up ${measure} for ${value}?`,
    `Show the records behind ${measure} for ${value}`,
  ]
}
