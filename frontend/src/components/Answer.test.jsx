import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it } from 'vitest'

import Answer from './Answer.jsx'

const base = {
  status: 'answered',
  sql: 'SELECT status, orders FROM t',
  columns: ['status', 'orders'],
  rows: [
    ['delivered', 20054],
    ['cancelled', 879],
  ],
  row_count: 2,
  truncated: false,
  total_rows: 2,
  chart: { type: 'bar', x: 'status', y: ['orders'], options: ['bar', 'pie'] },
  explanation: { summary: 'Mostly delivered.', steps: [], assumptions: [] },
  warnings: [],
  verified: false,
}

it('offers every chart type that fits, plus the table', async () => {
  const user = userEvent.setup()
  render(<Answer response={base} database="retail" onRate={() => {}} />)
  const options = screen.getAllByRole('radio').map((r) => r.getAttribute('aria-label'))
  expect(options).toEqual(['Bar chart', 'Pie chart', 'Table'])
  expect(screen.getByRole('radio', { name: 'Bar chart' })).toHaveAttribute('aria-checked', 'true')
  await user.click(screen.getByRole('radio', { name: 'Table' }))
  expect(screen.getByRole('table')).toBeInTheDocument()
})

it('says how many rows the full result has when only part is shown', () => {
  const capped = { ...base, chart: null, row_count: 500, truncated: true, total_rows: 36831 }
  render(<Answer response={capped} database="retail" onRate={() => {}} />)
  expect(screen.getByText('First 500 of 36,831 rows')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Download CSV (up to 100,000 rows)' })).toBeInTheDocument()
})

it('shows a single amount with two decimal places', () => {
  const metric = {
    ...base,
    columns: ['gross_revenue'],
    rows: [[2211795.7]],
    row_count: 1,
    total_rows: 1,
    chart: { type: 'metric', x: null, y: ['gross_revenue'], options: ['metric'] },
  }
  render(<Answer response={metric} database="retail" onRate={() => {}} />)
  expect(screen.getByText('2,211,795.70')).toBeInTheDocument()
})

it('explains an answer in tabs: steps, assumptions and the coloured query', async () => {
  const user = userEvent.setup()
  const explained = {
    ...base,
    explanation: { summary: 'Mostly delivered.', steps: ['Count orders by status.'], assumptions: ['Cancelled orders count.'] },
  }
  render(<Answer response={explained} database="retail" onRate={() => {}} />)
  await user.click(screen.getByText('How this was answered'))
  const tabs = screen.getAllByRole('tab').map((tab) => tab.textContent)
  expect(tabs).toEqual(['Steps', 'Assumptions', 'SQL'])
  expect(screen.getByText('Count orders by status.')).toBeInTheDocument()
  await user.click(screen.getByRole('tab', { name: 'SQL' }))
  expect(screen.getByText('SELECT')).toHaveClass('text-accent') // a keyword, coloured
  expect(screen.getByRole('button', { name: 'Copy the query' })).toBeInTheDocument()
})

it('names columns in plain words, with the real name on hover', () => {
  render(<Answer response={{ ...base, chart: null, columns: ['order_status', 'total_orders'] }} database="retail" onRate={() => {}} />)
  const heading = screen.getByRole('button', { name: 'Total orders' })
  expect(heading).toHaveAttribute('title', 'total_orders')
})
