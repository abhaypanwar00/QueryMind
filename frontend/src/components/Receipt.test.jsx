import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

import Answer from './Answer.jsx'

const receipt = {
  complete: true,
  lines: [
    { kind: 'tables', text: 'orders, order_items' },
    {
      kind: 'join',
      text: 'order_items on orders.order_id = order_items.order_id',
      detail: 'only orders rows with a match; repeats rows, so totals count some rows more than once',
      status: 'warn',
    },
    { kind: 'unmatched', text: '12 orders rows have no matching order_items, so they are left out', count: 12 },
    { kind: 'filter', text: "orders.status is not 'cancelled'", source: 'definition' },
    { kind: 'filter', text: 'orders.fee is more than 0', source: 'assumed' },
    { kind: 'measure', text: 'COUNT(*)', detail: 'counts one row per order_items row' },
    { kind: 'rows', text: '40 rows matched the joins and filters', count: 40 },
  ],
}

const answer = {
  status: 'answered',
  sql: 'SELECT COUNT(*) FROM orders',
  columns: ['n'],
  rows: [[40]],
  row_count: 1,
  truncated: false,
  total_rows: 1,
  chart: null,
  explanation: { summary: 'Forty.', steps: ['Count orders.'], assumptions: [] },
  warnings: [],
  verified: false,
  checks_passed: true,
}

it('opens the thought process on the receipt, before the steps', async () => {
  const user = userEvent.setup()
  render(<Answer response={{ ...answer, receipt }} database="retail" />)
  await user.click(screen.getByRole('button', { name: 'The Thought Process' }))
  expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['Receipt', 'Steps', 'SQL'])
  expect(screen.getByRole('tab', { name: 'Receipt' })).toHaveAttribute('aria-selected', 'true')

  const items = within(screen.getByRole('list', { name: 'Receipt' })).getAllByRole('listitem')
  expect(items).toHaveLength(7)
  expect(items[0]).toHaveTextContent('Readorders, order_items')
  expect(within(items[1]).getByText('This join repeats rows, so totals count some rows more than once')).toBeInTheDocument()
  expect(items[2]).toHaveTextContent('Left out12 orders rows have no matching order_items')
  // The tag appears twice (under the text on phones, at the right on wider screens); CSS shows one.
  expect(within(items[3]).getAllByText('Definition')[0]).toHaveAttribute('title', 'From a business definition your question uses')
  expect(within(items[4]).getAllByText('Assumed')[0]).toHaveClass('text-warn')
  expect(items[5]).toHaveTextContent('CountedCOUNT(*)counts one row per order_items row')
  expect(screen.getByText(/not written by the model/)).toBeInTheDocument()
  expect(screen.queryByText(/could not be checked/)).not.toBeInTheDocument()
})

it('says when part of the receipt could not be worked out', async () => {
  const user = userEvent.setup()
  render(<Answer response={{ ...answer, receipt: { ...receipt, complete: false } }} database="retail" />)
  await user.click(screen.getByRole('button', { name: 'The Thought Process' }))
  expect(screen.getByText(/could not be checked or counted in time/)).toBeInTheDocument()
})

it('keeps older answers without a receipt as they were', async () => {
  const user = userEvent.setup()
  render(<Answer response={answer} database="retail" />)
  await user.click(screen.getByRole('button', { name: 'The Thought Process' }))
  expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['Steps', 'SQL'])
})

it('names a saved choice and forgets it from the receipt', async () => {
  const user = userEvent.setup()
  const forget = vi.fn(() => Promise.resolve(null))
  const saved = {
    complete: true,
    lines: [
      { kind: 'saved', text: '“revenue” means net revenue', detail: 'your saved choice for this database', choice_id: 4 },
      { kind: 'filter', text: "orders.status is not 'cancelled'", source: 'saved' },
    ],
  }
  render(<Answer response={{ ...answer, receipt: saved }} database="retail" onForgetChoice={forget} />)
  await user.click(screen.getByRole('button', { name: 'The Thought Process' }))
  const items = within(screen.getByRole('list', { name: 'Receipt' })).getAllByRole('listitem')
  expect(items[0]).toHaveTextContent('Your choice“revenue” means net revenue')
  expect(within(items[1]).getAllByText('Saved choice')[0]).toBeInTheDocument()
  await user.click(within(items[0]).getByRole('button', { name: 'Forget' }))
  expect(forget).toHaveBeenCalledWith(4)
  expect(await within(items[0]).findByText(/Forgotten: you will be asked/)).toBeInTheDocument()
  expect(within(items[0]).queryByRole('button', { name: 'Forget' })).not.toBeInTheDocument()
})

it('offers no Forget in a shared, read-only chat', async () => {
  const user = userEvent.setup()
  const saved = { complete: true, lines: [{ kind: 'saved', text: '“revenue” means net revenue', choice_id: 4 }] }
  render(<Answer response={{ ...answer, receipt: saved }} database="retail" onForgetChoice={vi.fn()} readOnly />)
  await user.click(screen.getByRole('button', { name: 'The Thought Process' }))
  expect(screen.queryByRole('button', { name: 'Forget' })).not.toBeInTheDocument()
})
