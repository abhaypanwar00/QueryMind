import { expect, it } from 'vitest'

import { describeError } from './errors.js'

it('turns error messages into a plain title and what to do', () => {
  expect(describeError("The model's rate limit or quota is used up.")).toMatchObject({
    kind: 'busy',
    title: 'The model is busy',
  })
  expect(describeError('429 RESOURCE_EXHAUSTED: quota exceeded').kind).toBe('busy')
  expect(describeError('Too many questions from you in a short time. Try again in 3 minutes.')).toEqual({
    kind: 'limit',
    title: 'A short pause',
    detail: 'Too many questions from you in a short time. Try again in 3 minutes.',
  })
  expect(describeError('Cannot reach the QueryMind server. Is `querymind serve` running?').kind).toBe('offline')
  expect(describeError('Failed to fetch').title).toBe('Lost connection')
  expect(describeError('The query timed out.')).toEqual({
    kind: 'other',
    title: 'Something went wrong',
    detail: 'The query timed out.',
  })
})
