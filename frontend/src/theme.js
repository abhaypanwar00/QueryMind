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
    // While printing, the browser reports a light preference for its preview: ignore that, so the
    // page behind the print dialog keeps its colours. Once printing is over, check once more.
    let printing = false
    let timer
    const follow = () => {
      if (!printing && !document.body.classList.contains('qm-printing')) setDark(apply('system'))
    }
    const before = () => {
      printing = true
      clearTimeout(timer)
    }
    const after = () => {
      clearTimeout(timer)
      timer = setTimeout(() => {
        printing = false
        follow()
      }, 500)
    }
    const query = window.matchMedia('(prefers-color-scheme: dark)')
    query.addEventListener('change', follow)
    window.addEventListener('beforeprint', before)
    window.addEventListener('afterprint', after)
    return () => {
      clearTimeout(timer)
      query.removeEventListener('change', follow)
      window.removeEventListener('beforeprint', before)
      window.removeEventListener('afterprint', after)
    }
  }, [theme])

  return { theme, setTheme, dark }
}
