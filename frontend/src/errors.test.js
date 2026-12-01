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
  const skipped =
    "The model could not suggest follow-ups (BadRequestError: Error code: 400 - {'error': {'message': " +
    "'Tool choice is required, but model did not call a tool', 'code': 'tool_use_failed'}})."
  expect(describeError(skipped)).toEqual({
    kind: 'format',
    title: "The model's reply came back garbled",
    detail: 'It did not answer in the form QueryMind needs. Try again; it usually works the second time.',
  })
  expect(describeError('json_validate_failed: bad output').kind).toBe('format')
  expect(describeError('The query timed out.')).toEqual({
    kind: 'other',
    title: 'Something went wrong',
    detail: 'The query timed out.',
  })
})
