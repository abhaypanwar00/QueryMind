import { describe, expect, it } from 'vitest'

import { chartRows, formatValue } from './format.js'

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
