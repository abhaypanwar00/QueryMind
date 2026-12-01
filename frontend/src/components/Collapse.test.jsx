import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import Collapse from './Collapse.jsx'

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

const shown = (open) => (
  <Collapse open={open}>
    <p>Inside</p>
  </Collapse>
)

it('grows open, and shrinks closed before its content goes', () => {
  const { rerender } = render(shown(false))
  expect(screen.queryByText('Inside')).not.toBeInTheDocument()

  rerender(shown(true))
  const box = screen.getByText('Inside').closest('[data-collapse]')
  expect(box).toHaveAttribute('data-state', 'closed') // drawn closed first, so the opening animates
  act(() => vi.advanceTimersByTime(50))
  expect(box).toHaveAttribute('data-state', 'open')
  expect(box).not.toHaveAttribute('aria-hidden')

  rerender(shown(false))
  expect(box).toHaveAttribute('data-state', 'closed')
  expect(box).toHaveAttribute('aria-hidden', 'true') // still there while it shrinks, but not read out
  expect(screen.getByText('Inside')).toBeInTheDocument()
  act(() => vi.advanceTimersByTime(400))
  expect(screen.queryByText('Inside')).not.toBeInTheDocument()
})

it('stays open when reopened while closing', () => {
  const { rerender } = render(shown(true))
  act(() => vi.advanceTimersByTime(50))
  rerender(shown(false))
  act(() => vi.advanceTimersByTime(50))
  rerender(shown(true))
  act(() => vi.advanceTimersByTime(400))
  expect(screen.getByText('Inside').closest('[data-collapse]')).toHaveAttribute('data-state', 'open')
})
