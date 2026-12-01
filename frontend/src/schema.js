// Turning a database schema into things people without SQL can read: plain names and types,
// sentences about how tables connect, and positions for a map of the tables.

export const BOX = { width: 180, height: 72, gapX: 28, gapY: 56 }
// Boxes per row on the map: four fill the schema window at full size.
export const MAP_COLUMNS = 4

const words = (name) => name.replace(/[_-]+/g, ' ').trim()
const singular = (word) =>
  word.endsWith('ies') ? `${word.slice(0, -3)}y` : word.endsWith('ss') ? word : word.replace(/s$/, '')

// "order_items" -> "Order items"
export const tableTitle = (name) => {
  const text = words(name)
  return text.charAt(0).toUpperCase() + text.slice(1)
}
// "order_items" -> "order item" (one row of the table)
export const oneOf = (name) => singular(words(name).toLowerCase())
const many = (name) => words(name).toLowerCase()
const article = (phrase) => (/^[aeiou]/i.test(phrase) ? 'An' : 'A')

// ID, Text, Number, Date, Date & time or Yes/No, from the column's type and name.
export function friendlyType(column) {
  const name = column.name.toLowerCase()
  const type = (column.type ?? '').toLowerCase()
  if (column.primary_key || name === 'id' || name.endsWith('_id')) return 'ID'
  if (/bool/.test(type) || /^(is|has|can)_/.test(name)) return 'Yes/No'
  if (/timestamp|datetime/.test(type) || /(_at|_time|timestamp)$/.test(name)) return 'Date & time'
  if (/date/.test(type) || /(^|_)(date|day)$|_on$/.test(name)) return 'Date'
  if (/int|real|num|dec|float|double|money/.test(type)) return 'Number'
  return 'Text'
}

// "Patient ID", "PatientID" and "patient_id" all become "patientid".
const squash = (name) => name.toLowerCase().replace(/[^a-z0-9]/g, '')

// A table name and its likely singulars: "diagnoses" -> diagnoses, diagnosis, diagnos, diagnose.
function nameForms(table) {
  const base = squash(table)
  const forms = new Set([base])
  if (base.endsWith('ies')) forms.add(`${base.slice(0, -3)}y`)
  if (base.endsWith('ses')) forms.add(`${base.slice(0, -2)}is`)
  if (base.endsWith('es')) forms.add(base.slice(0, -2))
  if (base.endsWith('s')) forms.add(base.slice(0, -1))
  return [...forms]
}

// The column naming a table's rows: its declared key, else "id", else "<table>_id"
// ("patients" -> patient_id). Uploaded files never declare keys, so they rely on the names.
function keyColumn(table) {
  const declared = table.columns.filter((c) => c.primary_key)
  if (declared.length) return declared.length === 1 ? declared[0].name : null
  const own = new Set(nameForms(table.name).map((form) => `${form}id`))
  const column =
    table.columns.find((c) => squash(c.name) === 'id') ?? table.columns.find((c) => own.has(squash(c.name)))
  return column?.name ?? null
}

// Links between tables: declared foreign keys, plus columns whose name matches another table's
// key ("customer_id" -> customers.customer_id, or customers.id), marked `inferred`.
export function links(schema) {
  const found = []
  for (const table of schema.tables) {
    for (const key of table.foreign_keys ?? []) {
      found.push({ from: table.name, column: key.column, to: key.ref_table, inferred: false })
    }
  }
  const keys = new Map(schema.tables.map((t) => [t.name, keyColumn(t)]))
  const tableFor = new Map() // squashed column name -> the table it identifies
  for (const table of schema.tables) {
    const key = keys.get(table.name)
    if (!key) continue
    const names = squash(key) === 'id' ? nameForms(table.name).map((form) => `${form}id`) : [squash(key)]
    for (const name of names) if (!tableFor.has(name)) tableFor.set(name, table.name)
  }
  for (const table of schema.tables) {
    for (const column of table.columns) {
      if (column.name === keys.get(table.name)) continue
      const target = tableFor.get(squash(column.name))
      const declared = found.some((l) => l.from === table.name && l.column === column.name)
      if (target && target !== table.name && !declared) {
        found.push({ from: table.name, column: column.name, to: target, inferred: true })
      }
    }
  }
  return found
}

// "Each order belongs to one customer." and "A customer can have many orders."
export function connections(table, found) {
  const one = oneOf(table)
  return [
    ...found.filter((l) => l.from === table).map((l) => `Each ${one} belongs to one ${oneOf(l.to)}.`),
    ...found.filter((l) => l.to === table).map((l) => `${article(one)} ${one} can have many ${many(l.from)}.`),
  ]
}

// Positions for the map: tables that others point to on the top row, each other table one row
// below the lowest table it points to; within a row, tables sit under the tables they point to.
export function layoutMap(tables, found) {
  const parents = (name) => found.filter((l) => l.from === name && l.to !== name).map((l) => l.to)
  const level = new Map()
  const depth = (name, seen = new Set()) => {
    if (level.has(name)) return level.get(name)
    if (seen.has(name)) return 0 // a loop of links: stop here
    seen.add(name)
    const above = parents(name).filter((p) => tables.some((t) => t.name === p))
    const value = above.length ? 1 + Math.max(...above.map((p) => depth(p, seen))) : 0
    level.set(name, value)
    return value
  }
  tables.forEach((t) => depth(t.name))

  const levels = []
  for (const table of tables) (levels[level.get(table.name)] ??= []).push(table.name)
  const step = BOX.width + BOX.gapX
  // A level with more tables than fit wraps onto extra rows, so the map never has to shrink.
  const widest = Math.min(MAP_COLUMNS, Math.max(1, ...levels.filter(Boolean).map((names) => names.length)))
  const boxes = {}
  const xOf = new Map() // each placed table's centre
  let row = 0
  for (const names of levels) {
    if (!names) continue
    // Under the tables they point to: order by the average position of their parents.
    const placed = names
      .map((name, i) => {
        const above = parents(name).filter((p) => xOf.has(p))
        const centre = above.length ? above.reduce((s, p) => s + xOf.get(p), 0) / above.length : i * step
        return { name, centre }
      })
      .sort((a, b) => a.centre - b.centre)
      .map(({ name }) => name)
    for (let start = 0; start < placed.length; start += MAP_COLUMNS, row += 1) {
      const line = placed.slice(start, start + MAP_COLUMNS)
      const shift = ((widest - line.length) * step) / 2 // centred under the widest row
      line.forEach((name, c) => {
        boxes[name] = { x: shift + c * step, y: row * (BOX.height + BOX.gapY) }
        xOf.set(name, boxes[name].x + BOX.width / 2)
      })
    }
  }
  return {
    boxes,
    width: widest * BOX.width + (widest - 1) * BOX.gapX,
    height: row * BOX.height + Math.max(0, row - 1) * BOX.gapY,
  }
}
