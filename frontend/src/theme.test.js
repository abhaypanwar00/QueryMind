import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { useTheme } from './theme.js'

// A colour preference the test can change, like the operating system (or a print preview) does.
let prefersDark
let listeners
beforeEach(() => {
  vi.useFakeTimers()
  prefersDark = true
  listeners = new Set()
  localStorage.clear()
  vi.stubGlobal('matchMedia', () => ({
    get matches() {
      return prefersDark
    },
    addEventListener: (_, listener) => listeners.add(listener),
    removeEventListener: (_, listener) => listeners.delete(listener),
  }))
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const preferDark = (dark) => {
  prefersDark = dark
  act(() => listeners.forEach((listener) => listener()))
}

it('follows the system colour, except while printing', () => {
  const { result } = renderHook(() => useTheme())
  expect(result.current.dark).toBe(true)

  // Printing: the browser reports light for its preview, and the page stays dark.
  act(() => window.dispatchEvent(new Event('beforeprint')))
  preferDark(false)
  expect(document.documentElement).toHaveClass('dark')
  prefersDark = true
  act(() => window.dispatchEvent(new Event('afterprint')))
  act(() => vi.advanceTimersByTime(1000))
  expect(document.documentElement).toHaveClass('dark')

  // After printing, a real change is followed again.
  preferDark(false)
  expect(document.documentElement).not.toHaveClass('dark')
  expect(result.current.dark).toBe(false)
})
