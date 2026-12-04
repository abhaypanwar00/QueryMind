import { expect, it } from 'vitest'

import { BOX, connections, endLabel, friendlyType, layoutMap, linkCurve, links, tableTitle } from './schema.js'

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

it('says when a declared link may be empty and when it allows at most one row', () => {
  const key = (name, not_null, unique = false) => ({ ...col(name, 'INTEGER'), not_null, unique })
  const store = {
    tables: [
      { name: 'employees', columns: [{ ...key('employee_id', true, true), primary_key: true }], foreign_keys: [] },
      {
        name: 'orders',
        columns: [{ ...key('order_id', true, true), primary_key: true }, key('employee_id', false)],
        foreign_keys: [{ column: 'employee_id', ref_table: 'employees', ref_column: 'employee_id' }],
      },
      {
        name: 'product_returns',
        columns: [key('order_id', true, true)],
        foreign_keys: [{ column: 'order_id', ref_table: 'orders', ref_column: 'order_id' }],
      },
      {
        name: 'categories',
        columns: [{ ...key('category_id', true, true), primary_key: true }, key('parent_id', false)],
        foreign_keys: [{ column: 'parent_id', ref_table: 'categories', ref_column: 'category_id' }],
      },
    ],
  }
  const found = links(store)
  expect(connections('orders', found)).toEqual([
    'Each order may belong to one employee.',
    'An order can have at most one product return.',
  ])
  expect(connections('product_returns', found)).toEqual(['Each product return belongs to one order.'])
  expect(connections('categories', found)).toEqual([
    'Each category may belong to another category.',
    'A category can have many categories.',
  ])
})

it('keeps the plain wording for links matched by name, whose files declare nothing', () => {
  const upload = {
    tables: [
      { name: 'orders', columns: [{ ...col('order_id', 'INTEGER'), not_null: false, unique: false }], foreign_keys: [] },
      { name: 'returns', columns: [{ ...col('order_id', 'INTEGER'), not_null: false, unique: false }], foreign_keys: [] },
    ],
  }
  expect(connections('returns', links(upload))).toEqual(['Each return belongs to one order.'])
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

// Eight uploaded CSV files: no declared keys at all, only "<thing>_id" column names.
const upload = (name, ...columns) => ({ name, columns: columns.map((c) => col(c, 'TEXT')), foreign_keys: [] })
const HOSPITAL = {
  tables: [
    upload('appointments', 'appointment_id', 'patient_id', 'doctor_id', 'appointment_date'),
    upload('billing', 'bill_id', 'patient_id', 'appointment_id', 'amount'),
    upload('departments', 'department_id', 'name'),
    upload('diagnoses', 'diagnosis_id', 'appointment_id', 'description'),
    upload('doctors', 'DoctorID', 'Department ID', 'name'),
    upload('medications', 'medication_id', 'name'),
    upload('patients', 'patient_id', 'name'),
    upload('prescriptions', 'prescription_id', 'appointment_id', 'medication_id'),
  ],
}

it('links uploaded tables by their "<thing>_id" columns', () => {
  const found = links(HOSPITAL).map((l) => `${l.from}.${l.column} > ${l.to}`)
  expect(found).toEqual([
    'appointments.patient_id > patients',
    'appointments.doctor_id > doctors',
    'billing.patient_id > patients',
    'billing.appointment_id > appointments',
    'diagnoses.appointment_id > appointments',
    'doctors.Department ID > departments',
    'prescriptions.appointment_id > appointments',
    'prescriptions.medication_id > medications',
  ])
  expect(links(HOSPITAL).every((l) => l.inferred)).toBe(true)
})

it('links a column to a table whose key is just "id"', () => {
  const found = links({ tables: [upload('customers', 'id', 'name'), upload('orders', 'id', 'customer_id')] })
  expect(found).toEqual([{ from: 'orders', column: 'customer_id', to: 'customers', inferred: true }])
})

it('keeps the map at most four boxes wide, so boxes stay readable', () => {
  const widest = 4 * BOX.width + 3 * BOX.gapX
  const unlinked = layoutMap(HOSPITAL.tables, [])
  expect(unlinked.width).toBeLessThanOrEqual(widest)
  const rows = new Set(Object.values(unlinked.boxes).map((b) => b.y))
  expect(rows.size).toBe(2)
  const spots = Object.values(unlinked.boxes).map((b) => `${b.x},${b.y}`)
  expect(new Set(spots).size).toBe(spots.length)
  expect(unlinked.height).toBe(2 * BOX.height + BOX.gapY)

  const linked = layoutMap(HOSPITAL.tables, links(HOSPITAL))
  expect(linked.width).toBeLessThanOrEqual(widest)
  expect(linked.boxes.appointments.y).toBeGreaterThan(linked.boxes.doctors.y)
  expect(linked.boxes.doctors.y).toBeGreaterThan(linked.boxes.departments.y)
})

it('makes each row as tall as its tallest box, and starts the next row below it', () => {
  const found = links(HOSPITAL)
  const heights = { doctors: 140, patients: 90 } // measured; the rest use the smallest height
  const layout = layoutMap(HOSPITAL.tables, found, heights)
  const { doctors, patients, appointments, departments } = layout.boxes
  expect(doctors.y).toBe(patients.y)
  expect(doctors.height).toBe(140)
  expect(departments.height).toBe(BOX.height)
  expect(appointments.y).toBe(doctors.y + 140 + BOX.gapY)
  const bottom = Math.max(...Object.values(layout.boxes).map((b) => b.y + b.height))
  expect(layout.height).toBe(bottom)
})

it('spreads the lines entering a box across its top, in the order they come from', () => {
  const layout = layoutMap(HOSPITAL.tables, links(HOSPITAL))
  const { appointments, doctors, patients } = layout.boxes
  const fromDoctors = linkCurve(layout, { from: 'appointments', to: 'doctors', column: 'doctor_id' })
  const fromPatients = linkCurve(layout, { from: 'appointments', to: 'patients', column: 'patient_id' })
  const enters = (parts) => parts.at(-1)[3]
  expect(enters(fromDoctors).y).toBe(appointments.y)
  expect(enters(fromDoctors).x).not.toBe(enters(fromPatients).x)
  // Doctors sits left of patients, so its line comes in on the left.
  expect(doctors.x < patients.x).toBe(enters(fromDoctors).x < enters(fromPatients).x)
  for (const parts of [fromDoctors, fromPatients]) {
    expect(enters(parts).x).toBeGreaterThan(appointments.x)
    expect(enters(parts).x).toBeLessThan(appointments.x + BOX.width)
  }
  // A single line leaves from the middle of the box it starts at.
  const fromDepartments = linkCurve(layout, { from: 'doctors', to: 'departments', column: 'department_id' })
  const { departments } = layout.boxes
  expect(fromDepartments[0][0]).toEqual({ x: departments.x + BOX.width / 2, y: departments.y + departments.height })
})

it('tags a line with its column on top of the table that holds the column, where the line comes in', () => {
  const layout = layoutMap(HOSPITAL.tables, links(HOSPITAL))
  const parts = linkCurve(layout, { from: 'doctors', to: 'departments', column: 'department_id' })
  const port = parts.at(-1)[3]
  const size = { width: 80, height: 16 }
  const tag = endLabel(parts, size, [])
  expect(tag.x + size.width / 2).toBeCloseTo(port.x) // centred on the line
  expect(tag.y + size.height).toBeLessThan(port.y) // just above the box
  expect(port.y - (tag.y + size.height)).toBeLessThan(12)

  const higher = endLabel(parts, size, [tag]) // the spot is taken: it moves up the line
  const overlaps = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height
  expect(overlaps(higher, tag)).toBe(false)
  expect(higher.y).toBeLessThan(tag.y)
})

it('puts a table that is only pointed to one row above its nearest table, not always on top', () => {
  const layout = layoutMap(HOSPITAL.tables, links(HOSPITAL))
  const row = (name) => layout.boxes[name].y
  // Medications is pointed to only by prescriptions (fourth row), so it sits in the third row.
  expect(row('medications')).toBe(row('appointments'))
  expect(row('patients')).toBe(row('doctors')) // appointments, its nearest, is in the third row
  expect(row('departments')).toBeLessThan(row('doctors'))
})

it('runs a line that crosses a row through a gap in it, never behind a box', () => {
  const layout = layoutMap(HOSPITAL.tables, links(HOSPITAL))
  const { patients, billing, appointments } = layout.boxes
  expect(billing.y - patients.y).toBeGreaterThan(appointments.y - patients.y) // it crosses a row
  const parts = linkCurve(layout, { from: 'billing', to: 'patients', column: 'patient_id' })
  expect(parts.length).toBeGreaterThan(1)
  const passing = parts[1][0] // where it enters the row in between, straight down from there
  expect(parts[1][3].x).toBe(passing.x)
  const inRow = Object.values(layout.boxes).filter((b) => b.y === appointments.y)
  for (const box of inRow) expect(passing.x < box.x || passing.x > box.x + BOX.width).toBe(true)
  expect(layout.width).toBeLessThanOrEqual(4 * BOX.width + 3 * BOX.gapX)
})
