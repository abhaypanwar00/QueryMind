import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'

import Progress from './Progress.jsx'

it('ticks finished steps and labels retries', () => {
  render(
    <Progress
      steps={[
        { step: 'retrieve', label: 'Finding the relevant tables' },
        { step: 'generate', label: 'Writing SQL', attempt: 1 },
        { step: 'retry', label: 'Fixing a problem the checks found' },
        { step: 'generate', label: 'Writing SQL', attempt: 2 },
      ]}
    />,
  )
  const items = screen.getAllByRole('listitem').map((item) => item.textContent)
  expect(items).toEqual([
    '✓Finding the relevant tables',
    '✓Writing SQL',
    '✓Fixing a problem the checks found',
    'Writing SQL (attempt 2)',
  ])
})
