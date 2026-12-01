import { readdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'

import { expect, it } from 'vitest'

// Tests run from the frontend folder (in a browser-like setting, so the file's own URL is not a path).
const here = join(process.cwd(), 'src')
const components = join(here, 'components')
// The schema map highlights its boxes and lines in the accent colour on purpose.
const MAY_USE_ACCENT = new Set(['SchemaWindow.jsx'])

it('draws no accent-coloured borders, rings or outlines outside the schema map', () => {
  const offenders = readdirSync(components)
    .filter((file) => file.endsWith('.jsx') && !MAY_USE_ACCENT.has(file))
    .filter((file) => /\b(border|ring|outline)-accent\b/.test(readFileSync(join(components, file), 'utf8')))
  expect(offenders).toEqual([])
})

it('shows keyboard focus in a neutral colour, not the accent', () => {
  const css = readFileSync(join(here, 'index.css'), 'utf8')
  const focus = css.match(/:focus-visible\s*{([^}]*)}/)?.[1] ?? ''
  expect(focus).toMatch(/outline:/) // focus stays visible
  expect(focus).not.toMatch(/accent/)
})
