import { describe, expect, it } from 'vitest'

import { drillQuestions, drillTarget } from './drill.js'

describe('drillTarget', () => {
  it('names the picked row by its first text value and its measure', () => {
    const target = drillTarget(['sales_channel', 'orders'], ['web', 4773], { type: 'bar', x: 'sales_channel', y: ['orders'] })
    expect(target).toEqual({ value: 'web', measure: 'orders', amount: '4,773', period: false })
    // An ID is not the measure, and a name beats it as the value.
    expect(drillTarget(['customer_id', 'name', 'total_spend'], [7, 'Aditi Costa', 12067.17], null)).toMatchObject({
      value: 'Aditi Costa',
      measure: 'total spend',
    })
    expect(drillTarget(['month', 'net_revenue'], ['2025-03', 117082.21], { type: 'line', x: 'month', y: ['net_revenue'] })).toMatchObject({
      value: '2025-03',
      measure: 'net revenue',
      period: true,
    })
    expect(drillTarget(['n'], [42], { type: 'metric' })).toBeNull() // a single number: nothing to drill into
  })
})

describe('drillQuestions', () => {
  it('offers a trend, a breakdown and the records behind a value', () => {
    expect(drillQuestions({ value: 'web', measure: 'orders', period: false })).toEqual([
      'How did orders for web change month by month?',
      'What made up orders for web?',
      'Show the records behind orders for web',
    ])
  })

  it('compares a period with the one before instead of a trend', () => {
    expect(drillQuestions({ value: '2025-03', measure: 'net revenue', period: true })).toEqual([
      'What made up net revenue in 2025-03?',
      'How did net revenue in 2025-03 compare with the period before?',
      'Show the records behind net revenue in 2025-03',
    ])
  })
})
