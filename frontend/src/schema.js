// Turning a database schema into things people without SQL can read: plain names and types,
// sentences about how tables connect, and positions for a map of the tables.

export const BOX = { width: 180, height: 72, gapX: 28, gapY: 56 }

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

// Links between tables: declared foreign keys, plus "<x>_id" columns whose name matches another
// table's key (uploaded files never declare keys), marked `inferred`.
export function links(schema) {
  const found = []
  for (const table of schema.tables) {
    for (const key of table.foreign_keys ?? []) {
      found.push({ from: table.name, column: key.column, to: key.ref_table, inferred: false })
    }
  }
  const keyOf = new Map()
  for (const table of schema.tables) {
    for (const column of table.columns) if (column.primary_key) keyOf.set(column.name, table.name)
  }
  for (const table of schema.tables) {
    for (const column of table.columns) {
      const target = keyOf.get(column.name)
      const declared = found.some((l) => l.from === table.name && l.column === column.name)
      if (target && target !== table.name && !column.primary_key && !declared) {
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

  const rows = []
  for (const table of tables) (rows[level.get(table.name)] ??= []).push(table.name)
  const boxes = {}
  const columnOf = new Map()
  rows.forEach((names, r) => {
    if (!names) return
    // Under the tables they point to: order by the average position of their parents.
    const placed = names
      .map((name, i) => {
        const above = parents(name).filter((p) => columnOf.has(p))
        const centre = above.length ? above.reduce((s, p) => s + columnOf.get(p), 0) / above.length : i
        return { name, centre }
      })
      .sort((a, b) => a.centre - b.centre)
    placed.forEach(({ name }, c) => {
      columnOf.set(name, c)
      boxes[name] = { x: c * (BOX.width + BOX.gapX), y: r * (BOX.height + BOX.gapY) }
    })
  })
  const widest = Math.max(1, ...rows.filter(Boolean).map((names) => names.length))
  const filled = rows.filter(Boolean).length
  // Centre each row under the widest one.
  rows.forEach((names) => {
    if (!names) return
    const shift = ((widest - names.length) * (BOX.width + BOX.gapX)) / 2
    for (const name of names) boxes[name].x += shift
  })
  return {
    boxes,
    width: widest * BOX.width + (widest - 1) * BOX.gapX,
    height: filled * BOX.height + Math.max(0, rows.length - 1) * BOX.gapY,
  }
}
