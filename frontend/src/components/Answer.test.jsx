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
