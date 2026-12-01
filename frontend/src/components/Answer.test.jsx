import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, it, vi } from 'vitest'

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

it('opens as a table, with every chart type that fits one click away', async () => {
  const user = userEvent.setup()
  render(<Answer response={base} question="Orders by status?" database="retail" />)
  const options = screen.getAllByRole('radio').map((r) => r.getAttribute('aria-label'))
  expect(options).toEqual(['Table', 'Bar chart', 'Pie chart'])
  expect(screen.getByRole('radio', { name: 'Table' })).toHaveAttribute('aria-checked', 'true')
  expect(screen.getByRole('table')).toBeInTheDocument()
  await user.click(screen.getByRole('radio', { name: 'Bar chart' }))
  expect(screen.getByRole('radio', { name: 'Bar chart' })).toHaveAttribute('aria-checked', 'true')
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
})

it('opens the chart when the question asks for one', () => {
  const pie = { ...base, chart: { ...base.chart, type: 'pie' } }
  render(<Answer response={pie} question="Show orders by status as a pie chart" database="retail" />)
  expect(screen.getByRole('radio', { name: 'Pie chart' })).toHaveAttribute('aria-checked', 'true')
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
})

it('says how many rows the full result has when only part is shown', async () => {
  const user = userEvent.setup()
  const capped = { ...base, chart: null, row_count: 500, truncated: true, total_rows: 36831 }
  render(<Answer response={capped} database="retail" />)
  expect(screen.getByText('First 500 of 36,831 rows')).toBeInTheDocument()
  const download = screen.getByRole('button', { name: 'Download' })
  expect(download).toHaveAttribute('title', 'Download the full result (up to 100,000 rows)')
  await user.click(download)
  const menu = within(screen.getByRole('menu', { name: 'Download as' }))
  expect(menu.getAllByRole('menuitem').map((item) => item.textContent)).toEqual([
    'CSV',
    'Excel (.xlsx)',
    'JSON',
    'SQLite database',
    'PDF (print)',
  ])
})

it('copies the whole reply below it, and just the table beside the table', async () => {
  const user = userEvent.setup()
  const writeText = vi.fn(() => Promise.resolve())
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  render(<Answer response={{ ...base, chart: null }} database="retail" />)
  await user.click(screen.getByRole('button', { name: 'Copy reply' }))
  expect(writeText).toHaveBeenLastCalledWith('Mostly delivered.\n\nStatus\tOrders\ndelivered\t20054\ncancelled\t879')
  await user.click(screen.getByRole('button', { name: 'Copy table' }))
  expect(writeText).toHaveBeenLastCalledWith('Status\tOrders\ndelivered\t20054\ncancelled\t879')
  expect(await screen.findByText('Table copied (2 rows)')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /verified/ })).not.toBeInTheDocument()
  vi.unstubAllGlobals()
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
  render(<Answer response={metric} database="retail" />)
  expect(screen.getByText('2,211,795.70')).toBeInTheDocument()
})

it('shows the thought process in tabs: a step timeline, the assumptions in one box, the query', async () => {
  const user = userEvent.setup()
  const explained = {
    ...base,
    explanation: {
      summary: 'Mostly delivered.',
      steps: ['Count orders.', 'Group by status.'],
      assumptions: ['Cancelled orders count.', 'Dates are order dates.'],
    },
  }
  render(<Answer response={explained} database="retail" />)
  const toggle = screen.getByRole('button', { name: 'The Thought Process' })
  expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await user.click(toggle)
  expect(screen.getAllByRole('tab').map((tab) => tab.textContent)).toEqual(['Steps', 'Assumptions', 'SQL'])
  const steps = within(screen.getByRole('list', { name: 'Steps' }))
  expect(steps.getAllByRole('listitem').map((li) => li.textContent)).toEqual(['1Count orders.', '2Group by status.'])

  await user.click(screen.getByRole('tab', { name: 'Assumptions' }))
  const assumed = within(screen.getByRole('list', { name: 'Assumptions' }))
  expect(assumed.getAllByRole('listitem').map((li) => li.textContent)).toEqual([
    'Cancelled orders count.',
    'Dates are order dates.',
  ])
  expect(screen.getByText(/Decided for you/)).toBeInTheDocument()

  await user.click(screen.getByRole('tab', { name: 'SQL' }))
  expect(screen.getByText('SELECT')).toHaveClass('text-accent') // a keyword, coloured
  expect(screen.getByRole('button', { name: 'Copy the query' })).toBeInTheDocument()
})

it('names columns in plain words, with the real name on hover', () => {
  render(<Answer response={{ ...base, chart: null, columns: ['order_status', 'total_orders'] }} database="retail" />)
  const heading = screen.getByRole('button', { name: 'Total orders' })
  expect(heading).toHaveAttribute('title', 'total_orders')
})

it('names the result above the table, from its columns for older answers', () => {
  const titled = { ...base, explanation: { ...base.explanation, title: 'Delivered versus cancelled' } }
  const { unmount } = render(<Answer response={titled} database="retail" />)
  expect(screen.getByRole('heading', { name: 'Delivered versus cancelled' })).toBeInTheDocument()
  unmount()
  render(<Answer response={base} database="retail" />) // saved before titles existed
  expect(screen.getByRole('heading', { name: 'Orders by status' })).toBeInTheDocument()
})

it('shimmers in place of the summary and the title while the explanation is on its way', () => {
  render(<Answer response={{ ...base, explanation: null, explanation_pending: true }} database="retail" />)
  expect(screen.getByRole('status', { name: 'Explaining' })).toBeInTheDocument()
  expect(screen.queryByRole('heading', { name: 'Orders by status' })).not.toBeInTheDocument()
})

it('shows no table, title, row count or download when nothing matched', () => {
  const nothing = {
    ...base,
    chart: null,
    rows: [],
    row_count: 0,
    total_rows: 0,
    explanation: { summary: 'No orders matched.', steps: [], assumptions: [], title: 'Orders' },
  }
  render(<Answer response={nothing} database="retail" />)
  expect(screen.getByText('No orders matched.')).toBeInTheDocument()
  for (const gone of [/^Orders$/, /No rows/, /0 rows/]) expect(screen.queryByText(gone)).not.toBeInTheDocument()
  expect(screen.queryByRole('table')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Copy table' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Download' })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Copy reply' })).toBeInTheDocument()
})
