import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'

import ResultTable from './ResultTable.jsx'

it('shows ten rows until expanded and right-aligns numbers', async () => {
  const rows = Array.from({ length: 12 }, (_, i) => [`city ${i}`, i * 1000])
  render(<ResultTable columns={['city', 'orders']} rows={rows} truncated={false} />)
  expect(screen.getAllByRole('row')).toHaveLength(11) // header + 10
  expect(screen.getByText('9,000')).toBeInTheDocument()
  expect(screen.queryByText('11,000')).not.toBeInTheDocument()
  expect(screen.getByRole('columnheader', { name: 'orders' })).toHaveClass('text-right')
  await userEvent.click(screen.getByRole('button', { name: 'Show all' }))
  expect(screen.getAllByRole('row')).toHaveLength(13)
  expect(screen.getByText('11,000')).toBeInTheDocument()
  expect(screen.getByText('12 rows')).toBeInTheDocument()
})
