import { useEffect, useState } from 'react'

const KEY = 'querymind.theme'
export const THEMES = ['system', 'light', 'dark']

const prefersDark = () => window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? false

function apply(theme) {
  const dark = theme === 'dark' || (theme === 'system' && prefersDark())
  document.documentElement.classList.toggle('dark', dark)
  return dark
}

// The chosen theme (remembered in the browser) and whether dark mode is currently showing.
export function useTheme() {
  const [theme, setTheme] = useState(() => localStorage.getItem(KEY) || 'system')
  const [dark, setDark] = useState(() => apply(theme))

  useEffect(() => {
    localStorage.setItem(KEY, theme)
    setDark(apply(theme))
    if (theme !== 'system' || !window.matchMedia) return undefined
    const query = window.matchMedia('(prefers-color-scheme: dark)')
    const follow = () => setDark(apply('system'))
    query.addEventListener('change', follow)
    return () => query.removeEventListener('change', follow)
  }, [theme])

  return { theme, setTheme, dark }
}
