import { expect, it } from 'vitest'

import { connections, friendlyType, layoutMap, links, tableTitle } from './schema.js'

const col = (name, type, primary_key = false) => ({ name, type, primary_key, note: '' })
const RETAIL = {
  tables: [
    { name: 'customers', columns: [col('customer_id', 'INTEGER', true), col('signup_date', 'TEXT')], foreign_keys: [] },
    { name: 'campaigns', columns: [col('campaign_id', 'INTEGER', true)], foreign_keys: [] },
    {
      name: 'orders',
      columns: [col('order_id', 'INTEGER', true), col('customer_id', 'INTEGER'), col('campaign_id', 'INTEGER')],
      foreign_keys: [
        { column: 'customer_id', ref_table: 'customers', ref_column: 'customer_id' },
        { column: 'campaign_id', ref_table: 'campaigns', ref_column: 'campaign_id' },
      ],
    },
    {
      name: 'order_items',
      columns: [col('order_item_id', 'INTEGER', true), col('order_id', 'INTEGER')],
      foreign_keys: [{ column: 'order_id', ref_table: 'orders', ref_column: 'order_id' }],
    },
    // An upload: no declared keys, but its column name matches the orders key.
    { name: 'returns', columns: [col('order_id', 'INTEGER'), col('refunded', 'BOOLEAN')], foreign_keys: [] },
  ],
}

it('gives columns types people know', () => {
  expect(friendlyType(col('order_id', 'INTEGER', true))).toBe('ID')
  expect(friendlyType(col('customer_id', 'INTEGER'))).toBe('ID')
  expect(friendlyType(col('order_date', 'TEXT'))).toBe('Date')
  expect(friendlyType(col('created_at', 'TIMESTAMP'))).toBe('Date & time')
  expect(friendlyType(col('amount', 'REAL'))).toBe('Number')
  expect(friendlyType(col('price', 'NUMERIC(10,2)'))).toBe('Number')
  expect(friendlyType(col('is_active', 'INTEGER'))).toBe('Yes/No')
  expect(friendlyType(col('refunded', 'BOOLEAN'))).toBe('Yes/No')
  expect(friendlyType(col('status', 'VARCHAR(20)'))).toBe('Text')
})

it('names tables in plain words', () => {
  expect(tableTitle('order_items')).toBe('Order items')
  expect(tableTitle('Customers')).toBe('Customers')
})

it('finds declared links and links matched by column name', () => {
  const found = links(RETAIL)
  expect(found.map((l) => `${l.from}.${l.column} > ${l.to}${l.inferred ? ' (by name)' : ''}`)).toEqual([
    'orders.customer_id > customers',
    'orders.campaign_id > campaigns',
    'order_items.order_id > orders',
    'returns.order_id > orders (by name)',
  ])
})

it('describes each table’s links in sentences', () => {
  const found = links(RETAIL)
  expect(connections('orders', found)).toEqual([
    'Each order belongs to one customer.',
    'Each order belongs to one campaign.',
    'An order can have many order items.',
    'An order can have many returns.',
  ])
  expect(connections('customers', found)).toEqual(['A customer can have many orders.'])
})

it('lays tables out in rows: tables others point to on top', () => {
  const layout = layoutMap(RETAIL.tables, links(RETAIL))
  const row = (name) => layout.boxes[name].y
  expect(row('customers')).toBe(row('campaigns'))
  expect(row('orders')).toBeGreaterThan(row('customers'))
  expect(row('order_items')).toBeGreaterThan(row('orders'))
  expect(row('returns')).toBe(row('order_items'))
  const xs = Object.values(layout.boxes).map((b) => `${b.x},${b.y}`)
  expect(new Set(xs).size).toBe(xs.length) // no two boxes in the same place
  expect(layout.width).toBeGreaterThan(0)
  expect(layout.height).toBeGreaterThan(row('order_items'))
})
