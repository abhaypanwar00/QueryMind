import { describe, expect, it } from 'vitest'

import { axisFormatter, chartRows, isPercent, monthFormatter, columnFormatter, columnLabel, columnTitle, formatValue, isMoney, modelName } from './format.js'

describe('formatValue', () => {
  it.each([
    [null, '—'],
    [9602, '9,602'],
    [219.16389591178051, '219.16'],
    [0.12715443442529392, '0.127'],
    ['web', 'web'],
  ])('formats %s as %s', (value, expected) => {
    expect(formatValue(value)).toBe(expected)
  })
})

describe('chartRows', () => {
  it('turns rows into objects keyed by column', () => {
    expect(chartRows(['channel', 'orders'], [['web', 3], ['app', 2]])).toEqual([
      { channel: 'web', orders: 3 },
      { channel: 'app', orders: 2 },
    ])
  })
})

describe('columnFormatter', () => {
  it('shows IDs, years and codes as they are, without thousands separators', () => {
    expect(columnFormatter([2218, 11508], 'order_id')(11508)).toBe('11508')
    expect(columnFormatter([2025], 'year')(2025)).toBe('2025')
    expect(columnFormatter([2025], 'order_count')(2025)).toBe('2,025') // a count is a number
  })

  it('shows every amount in a column with decimals to two places', () => {
    const format = columnFormatter([170473.4, 88039.67, 303658])
    expect([170473.4, 88039.67, 303658].map(format)).toEqual(['170,473.40', '88,039.67', '303,658.00'])
  })

  it('leaves whole numbers, small fractions and text as they were', () => {
    expect(columnFormatter([1, 20, 300])(20)).toBe('20')
    expect(columnFormatter([0.127, 0.5])(0.127)).toBe('0.127')
    expect(columnFormatter(['web', 'app'])('web')).toBe('web')
    expect(columnFormatter([1.5, null])(null)).toBe('—')
  })
})

describe('modelName', () => {
  it.each([
    ['google_genai:gemini-3.5-flash-lite', 'Gemini 3.5 Flash Lite (Google)'],
    ['groq:openai/gpt-oss-120b', 'GPT OSS 120b (Groq)'],
    ['anthropic:claude-x', 'Claude X (Anthropic)'],
    ['unknown', 'unknown'],
    [undefined, ''],
  ])('names %s as %s', (spec, expected) => {
    expect(modelName(spec)).toBe(expected)
  })
})

describe('columnLabel', () => {
  it('turns column names into plain words', () => {
    expect(columnLabel('net_revenue')).toBe('Net revenue')
    expect(columnLabel('mom_growth_pct')).toBe('Mom growth %')
    expect(columnLabel('customer_id')).toBe('Customer ID')
    expect(columnLabel('avg_order_value')).toBe('Average order value')
    expect(columnLabel('COUNT(*)')).toBe('Count')
    expect(columnLabel('SUM(amount)')).toBe('Sum of amount')
    expect(columnLabel('totalRevenue')).toBe('Total revenue')
    expect(columnLabel('Region')).toBe('Region')
    expect(columnLabel('')).toBe('')
  })
})

describe('columnTitle', () => {
  it('names a result from its columns: the numbers, by what they are grouped by', () => {
    expect(columnTitle(['net_revenue'], [[1932468.46]])).toBe('Net revenue')
    expect(columnTitle(['sales_channel', 'orders'], [['web', 4773]])).toBe('Orders by sales channel')
    expect(columnTitle(['month', 'revenue', 'orders'], [['2025-01', 5, 2]])).toBe('Revenue and orders by month')
    expect(columnTitle(['customer_id', 'total_spend'], [[7, 12067.17]])).toBe('Total spend by customer ID')
    expect(columnTitle(['city', 'country'], [['Pune', 'India']])).toBe('City and country')
    expect(columnTitle(['a', 'b', 'c', 'd', 'e'], [[1, 2, 3, 4, 5]])).toBe('A, b, c and 2 more')
    expect(columnTitle([], [])).toBe('')
  })
})

describe('money in the database\'s currency', () => {
  it('knows money columns by their names', () => {
    for (const name of ['revenue', 'total_revenue', 'unit_price', 'amount_spent', 'avg_order_value', 'profit', 'SUM(amount)']) {
      expect(isMoney(name)).toBe(true)
    }
    for (const name of ['order_count', 'units_sold', 'revenue_pct', 'return_rate', 'customer_id', 'avg_rating', 'orders']) {
      expect(isMoney(name)).toBe(false)
    }
  })

  it('writes money columns with the currency, and leaves the rest as they were', () => {
    expect(columnFormatter([14806922.35, 1.5], 'revenue', 'INR')(14806922.35)).toBe('₹14,806,922.35')
    expect(columnFormatter([500, 1200], 'unit_price', 'USD')(1200)).toBe('$1,200')
    expect(columnFormatter([500, 1200], 'unit_price', 'USD')(null)).toBe('—')
    expect(columnFormatter([3, 4], 'order_count', 'INR')(4)).toBe('4')
    expect(columnFormatter([14806922.35, 1.5], 'revenue')(14806922.35)).toBe('14,806,922.35') // no currency known
    expect(columnFormatter([10.5, 2], 'revenue', 'NOT A CODE')(10.5)).toBe('10.50') // a bad code is ignored
  })

  it('shortens money on a chart axis', () => {
    expect(axisFormatter(['revenue'], 'INR')(1648109.9)).toBe('₹1.6M')
    expect(axisFormatter(['revenue', 'order_count'], 'INR')(1648109.9)).toBe('1,648,109.9') // mixed: plain
    expect(axisFormatter(['revenue'], null)(1648109.9)).toBe('1,648,109.9')
  })
})

describe('months', () => {
  it('names months written as numbers', () => {
    expect(monthFormatter(['2025-11', '2025-12', null], 'month')('2025-11')).toBe('Nov 2025')
    expect(monthFormatter(['2024-01', '2025-12'], 'period')('2024-01')).toBe('Jan 2024')
    expect(monthFormatter(['01', '02', '12'], 'month')('02')).toBe('Feb')
    expect(monthFormatter([1, 7, 12], 'order_month')(7)).toBe('Jul')
    expect(monthFormatter([1, 7, 12], 'order_month')(null)).toBe('—')
  })

  it('leaves columns alone unless every value is a month', () => {
    expect(monthFormatter(['2025-11', 'Unknown'], 'month')).toBeNull()
    expect(monthFormatter([1, 13], 'month')).toBeNull()
    expect(monthFormatter([1, 7, 12], 'store_id')).toBeNull() // numbers 1-12, but not months
    expect(monthFormatter(['2025-11-03'], 'day')).toBeNull() // whole dates stay as they are
    expect(monthFormatter([], 'month')).toBeNull()
  })

  it('shows month names in tables', () => {
    expect(columnFormatter(['01', '02'], 'month')('01')).toBe('Jan')
    expect(columnFormatter(['2025-11'], 'month')('2025-11')).toBe('Nov 2025')
  })
})

describe('percentages', () => {
  it('knows percentage columns by name, and rates and shares by their values too', () => {
    expect(isPercent('revenue_pct', [12.5])).toBe(true)
    expect(isPercent('growth_percent', [0.4])).toBe(true)
    expect(isPercent('share_percentage', [3])).toBe(true)
    expect(isPercent('share', [35.2, 64.8])).toBe(true)
    expect(isPercent('return_rate', [4.1, 2])).toBe(true)
    expect(isPercent('return_rate', [0.041, 0.02])).toBe(false) // a fraction, not a percentage
    expect(isPercent('rate_count', [40])).toBe(false)
    expect(isPercent('revenue', [40])).toBe(false)
  })

  it('writes percentages with %, in tables, tooltips and on the axis', () => {
    expect(columnFormatter([12.5, 40.25], 'revenue_pct')(12.5)).toBe('12.50%')
    expect(columnFormatter([40, 60], 'share')(40)).toBe('40%')
    expect(columnFormatter([40, 60], 'share')(null)).toBe('—')
    expect(columnFormatter([0.04], 'return_rate')(0.04)).toBe('0.04')
    expect(axisFormatter(['revenue_pct'], null, [[12.5]])(30)).toBe('30%')
    expect(axisFormatter(['revenue_pct', 'revenue'], 'INR', [[12.5], [10]])(30)).toBe('30')
  })
})
