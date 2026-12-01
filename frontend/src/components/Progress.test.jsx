import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import Progress from './Progress.jsx'

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

const line = () => screen.getByTestId('progress-text').textContent

it('shows one line that changes with the step, with the plain step for screen readers', () => {
  const { rerender } = render(<Progress steps={[]} />)
  expect(line()).toBe('Warming up…')
  expect(screen.getByRole('status')).toHaveTextContent('Starting')

  rerender(<Progress steps={[{ step: 'retrieve', label: 'Finding the relevant tables' }]} />)
  expect(line()).toBe('Rummaging through the tables…')
  expect(screen.getByRole('status')).toHaveTextContent('Finding the relevant tables')

  const writing = { step: 'generate', label: 'Writing SQL', attempt: 1 }
  rerender(<Progress steps={[writing]} />)
  expect(line()).toBe('Drafting the SQL…')
  rerender(<Progress steps={[writing, { ...writing, attempt: 2 }]} />)
  expect(line()).toBe('Taking another swing at the SQL…')

  // A step without its own wording uses the server's label.
  rerender(<Progress steps={[{ step: 'something_new', label: 'Doing something new' }]} />)
  expect(line()).toBe('Doing something new…')
  expect(screen.queryAllByRole('listitem')).toHaveLength(0) // no list of ticked steps any more
})

it('runs a timer from 0s while it works', () => {
  render(<Progress steps={[]} />)
  expect(screen.getByText('0s')).toBeInTheDocument()
  act(() => vi.advanceTimersByTime(7000))
  expect(screen.getByText('7s')).toBeInTheDocument()
})

it('counts from when the question started, so coming back to it keeps the time', () => {
  render(<Progress steps={[]} since={Date.now() - 42_000} />)
  expect(screen.getByText('42s')).toBeInTheDocument()
  act(() => vi.advanceTimersByTime(3000))
  expect(screen.getByText('45s')).toBeInTheDocument()
})
