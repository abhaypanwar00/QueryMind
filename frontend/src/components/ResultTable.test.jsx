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

it('numbers the rows as shown in an Index column, also after sorting', async () => {
  render(<ResultTable columns={['channel', 'orders']} rows={[['web', 4773], ['app', 1414]]} />)
  expect(screen.getAllByRole('columnheader')[0]).toHaveTextContent('Index')
  const indexes = () => screen.getAllByRole('rowheader').map((cell) => cell.textContent)
  expect(indexes()).toEqual(['1', '2'])
  await userEvent.click(screen.getByRole('button', { name: /orders/i }))
  expect(firstColumn()).toEqual(['app', 'web'])
  expect(indexes()).toEqual(['1', '2'])
})

it('writes money columns in the database\'s currency', () => {
  render(<ResultTable columns={['store', 'revenue', 'orders']} rows={[['Delhi', 1648109.9, 120], ['Pune', 25.5, 3]]} currency="INR" />)
  expect(screen.getByRole('cell', { name: '₹1,648,109.90' })).toBeInTheDocument()
  expect(screen.getByRole('cell', { name: '120' })).toBeInTheDocument() // a count stays a number
})
