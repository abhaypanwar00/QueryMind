import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'

import ResultTable from './ResultTable.jsx'

const firstColumn = () =>
  screen.getAllByRole('row').slice(1).map((row) => within(row).getAllByRole('cell')[0].textContent)

it('sorts by a column: ascending, descending, then back to the original order', async () => {
  const rows = [['web', 4773], ['marketplace', 1414], ['app', null], ['mobile', 3415]]
  render(<ResultTable columns={['channel', 'orders']} rows={rows} />)
  expect(screen.getByRole('columnheader', { name: /orders/i })).toHaveClass('text-right')
  const header = screen.getByRole('button', { name: /orders/i })

  await userEvent.click(header)
  expect(firstColumn()).toEqual(['marketplace', 'mobile', 'web', 'app']) // empty values last
  await userEvent.click(header)
  expect(firstColumn()).toEqual(['web', 'mobile', 'marketplace', 'app']) // still last
  expect(screen.getByRole('columnheader', { name: /orders/i })).toHaveAttribute('aria-sort', 'descending')
  await userEvent.click(header)
  expect(firstColumn()).toEqual(['web', 'marketplace', 'app', 'mobile'])
})

it('shows every row, formatted', () => {
  const rows = Array.from({ length: 40 }, (_, i) => [`city ${i}`, i * 1000])
  render(<ResultTable columns={['city', 'orders']} rows={rows} />)
  expect(screen.getAllByRole('row')).toHaveLength(41)
  expect(screen.getByText('39,000')).toBeInTheDocument()
})
