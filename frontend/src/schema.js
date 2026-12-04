// Turning a database schema into things people without SQL can read: plain names and types,
// sentences about how tables connect, and positions for a map of the tables.

// `height` is the smallest a box gets; a box grows to fit its table's description.
export const BOX = { width: 200, height: 72, gapX: 28, gapY: 72 }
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
// key ("customer_id" -> customers.customer_id, or customers.id), marked `inferred`. A declared link
// is `optional` when its column may be empty (no NOT NULL) and `single` when no two rows share a
// value (UNIQUE). Uploaded files declare neither, so links found by name say nothing about them.
export function links(schema) {
  const found = []
  for (const table of schema.tables) {
    for (const key of table.foreign_keys ?? []) {
      const column = table.columns.find((c) => c.name === key.column)
      const optional = column?.not_null === false && !column.primary_key
      const single = column?.unique === true
      found.push({ from: table.name, column: key.column, to: key.ref_table, inferred: false, optional, single })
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

// "Each order belongs to one customer." and "A customer can have many orders.", or "may belong to"
// when the link can be empty and "at most one" when it is unique.
export function connections(table, found) {
  const one = oneOf(table)
  const owner = (l) => (l.to === l.from ? `another ${one}` : `one ${oneOf(l.to)}`)
  const owned = (l) => (l.single ? `at most one ${oneOf(l.from)}` : `many ${many(l.from)}`)
  return [
    ...found.filter((l) => l.from === table).map((l) => `Each ${one} ${l.optional ? 'may belong' : 'belongs'} to ${owner(l)}.`),
    ...found.filter((l) => l.to === table).map((l) => `${article(one)} ${one} can have ${owned(l)}.`),
  ]
}

// Positions for the map: each table one row below the lowest table it points to, and a table that
// points nowhere one row above the highest table pointing to it, so few lines skip a row. A line
// that does skip rows gets a narrow slot of its own in each row it crosses (a "virtual node"), so
// it runs through a gap rather than behind a box. Within a row, tables and slots sit under what they
// point to. `heights` holds each box's measured height; a row is as tall as its tallest box.
// Returns `boxes` (x, y, height per table), `slots` (the passing points of long lines), `ports`
// (where each line leaves and enters its boxes, see `spreadPorts`), and the map's width and height.
export function layoutMap(tables, found, heights = {}) {
  const present = new Set(tables.map((t) => t.name))
  const joins = found.filter((l) => l.from !== l.to && present.has(l.from) && present.has(l.to))
  const parents = (name) => joins.filter((l) => l.from === name).map((l) => l.to)
  const level = new Map()
  const depth = (name, seen = new Set()) => {
    if (level.has(name)) return level.get(name)
    if (seen.has(name)) return 0 // a loop of links: stop here
    seen.add(name)
    const above = parents(name)
    const value = above.length ? 1 + Math.max(...above.map((p) => depth(p, seen))) : 0
    level.set(name, value)
    return value
  }
  tables.forEach((t) => depth(t.name))
  for (const table of tables) {
    const below = joins.filter((l) => l.to === table.name).map((l) => level.get(l.from))
    if (level.get(table.name) === 0 && below.length) level.set(table.name, Math.min(...below) - 1)
  }

  // What each item sits under: a table under the tables it points to, or under the last slot of a
  // long line; a slot under the item before it on its line.
  const above = new Map(tables.map((t) => [t.name, []]))
  const items = new Map(tables.map((t) => [t.name, { level: level.get(t.name), width: BOX.width }]))
  for (const link of joins) {
    let previous = link.to
    for (let r = level.get(link.to) + 1; r < level.get(link.from); r += 1) {
      const slot = slotId(link, r)
      items.set(slot, { level: r, width: SLOT_WIDTH })
      above.set(slot, [previous])
      previous = slot
    }
    above.get(link.from).push(previous)
  }

  const levels = []
  for (const [id, item] of items) (levels[item.level] ??= []).push(id)
  const centreOf = new Map() // placed items' centres, measured from the map's middle
  const placedRows = []
  let y = 0
  for (const ids of levels) {
    if (!ids) continue
    const ordered = ids
      .map((id, i) => {
        const over = above.get(id).filter((p) => centreOf.has(p))
        // An item that points nowhere goes after the items sitting under theirs.
        const centre = over.length ? over.reduce((s, p) => s + centreOf.get(p), 0) / over.length : Infinity
        return { id, centre, i }
      })
      .sort((a, b) => a.centre - b.centre || a.i - b.i) // Infinity - Infinity is NaN: a tie
      .map(({ id }) => id)
    // A level with more tables than fit wraps onto extra rows, so the map never has to shrink.
    const lines = [[]]
    for (const id of ordered) {
      const line = lines.at(-1)
      if (!isSlot(id) && line.filter((x) => !isSlot(x)).length === MAP_COLUMNS) lines.push([id])
      else line.push(id)
    }
    for (const line of lines) {
      const total = line.reduce((s, id) => s + items.get(id).width, 0) + (line.length - 1) * BOX.gapX
      const tall = Math.max(BOX.height, ...line.filter((id) => !isSlot(id)).map((id) => heights[id] ?? 0))
      let x = -total / 2
      for (const id of line) {
        const { width } = items.get(id)
        centreOf.set(id, x + width / 2)
        placedRows.push({ id, x, y, height: isSlot(id) ? tall : Math.max(BOX.height, heights[id] ?? 0) })
        x += width + BOX.gapX
      }
      y += tall + BOX.gapY
    }
  }
  const left = Math.min(0, ...placedRows.map((p) => p.x))
  const right = Math.max(0, ...placedRows.map((p) => p.x + items.get(p.id).width))
  const boxes = {}
  const slots = {}
  for (const { id, x, y: top, height } of placedRows) {
    if (isSlot(id)) slots[id] = { x: x - left + SLOT_WIDTH / 2, y: top, height }
    else boxes[id] = { x: x - left, y: top, height }
  }
  const ports = spreadPorts(joins, boxes, slots)
  return { boxes, slots, ports, width: right - left, height: placedRows.length ? y - BOX.gapY : 0 }
}

const linkKey = (link) => `${link.from}.${link.column}`

// Where each line meets its boxes, so lines sharing a box do not bunch at its middle: the lines
// entering a box's top are spread evenly across it, ordered by where each comes from, and the lines
// leaving its bottom likewise by where each goes. `ports[key]` is { out, in }: the x on the bottom
// of the table pointed to, and the x on the top of the table pointing.
function spreadPorts(joins, boxes, slots) {
  const passing = (link) =>
    Object.entries(slots)
      .filter(([id]) => id.startsWith(`~${linkKey(link)}@`))
      .map(([, slot]) => slot)
      .sort((a, b) => a.y - b.y)
  const centre = (name) => boxes[name].x + BOX.width / 2
  const ports = Object.fromEntries(joins.map((l) => [linkKey(l), { out: centre(l.to), in: centre(l.from) }]))
  const spread = (name, lines, side, towards) => {
    lines
      .map((link) => ({ link, at: towards(link) }))
      .sort((a, b) => a.at - b.at)
      .forEach(({ link }, i) => {
        ports[linkKey(link)][side] = boxes[name].x + (BOX.width * (i + 0.5)) / lines.length
      })
  }
  for (const name of Object.keys(boxes)) {
    // Entering from above: ordered by the x the line arrives from (its last slot, else its table).
    spread(name, joins.filter((l) => l.from === name), 'in', (l) => passing(l).at(-1)?.x ?? centre(l.to))
    // Leaving below: ordered by the x the line heads to (its first slot, else its table).
    spread(name, joins.filter((l) => l.to === name), 'out', (l) => passing(l)[0]?.x ?? centre(l.from))
  }
  return ports
}

const SLOT_WIDTH = 24
const slotId = (link, row) => `~${link.from}.${link.column}@${row}`
const isSlot = (id) => id.startsWith('~')

// A straight piece of a line, as a Bézier whose control points sit on it.
const straight = (a, b) => [a, { x: a.x, y: a.y + (b.y - a.y) / 3 }, { x: b.x, y: b.y - (b.y - a.y) / 3 }, b]
// A curve leaving `a` straight down and arriving at `b` straight down.
const bend = (a, b) => {
  const half = (b.y - a.y) / 2
  return [a, { x: a.x, y: a.y + half }, { x: b.x, y: b.y - half }, b]
}

// The line drawn for a link, as cubic Bézier pieces (four points each): from the bottom of the table
// pointed to, through the slots of any rows in between, to the top of the table pointing to it. Two
// tables in one row are joined by an arc over the top.
export function linkCurve(layout, link) {
  const child = layout.boxes[link.from]
  const parent = layout.boxes[link.to]
  const port = layout.ports?.[linkKey(link)]
  const cx = port?.in ?? child.x + BOX.width / 2
  const px = port?.out ?? parent.x + BOX.width / 2
  if (child.y === parent.y) {
    return [[{ x: cx, y: child.y }, { x: cx, y: child.y - 40 }, { x: px, y: parent.y - 40 }, { x: px, y: parent.y }]]
  }
  const passing = Object.entries(layout.slots ?? {})
    .filter(([id]) => id.startsWith(`~${linkKey(link)}@`))
    .map(([, slot]) => slot)
    .sort((a, b) => a.y - b.y)
  const parts = []
  let at = { x: px, y: parent.y + parent.height }
  for (const slot of passing) {
    const top = { x: slot.x, y: slot.y }
    const bottom = { x: slot.x, y: slot.y + slot.height }
    parts.push(bend(at, top), straight(top, bottom))
    at = bottom
  }
  parts.push(bend(at, { x: cx, y: child.y }))
  return parts
}

const overlaps = (a, b) => a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height
const TAG_GAP = 4

// Where a line's tag goes: a `size` rectangle centred on the line just above the box it enters
// (the table holding the column), so each tag sits on its own table. When that spot is taken (by a
// box or a tag in `taken`), it moves up the line, then to either side.
export function endLabel(parts, size, taken) {
  const end = parts.at(-1)[3]
  const spot = (dx, level) => ({
    x: end.x - size.width / 2 + dx,
    y: end.y - TAG_GAP - size.height - level * (size.height + TAG_GAP),
    ...size,
  })
  const aside = size.width / 2 + TAG_GAP
  for (const dx of [0, aside, -aside]) {
    for (const level of [0, 1, 2]) {
      const candidate = spot(dx, level)
      if (!taken.some((rect) => overlaps(candidate, rect))) return candidate
    }
  }
  return spot(0, 0)
}
