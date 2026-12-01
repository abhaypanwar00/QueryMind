import { useEffect, useMemo, useState } from 'react'

import { BOX, connections, friendlyType, layoutMap, links, tableTitle } from '../schema.js'
import Icon from './Icon.jsx'
import { Bar, Loading } from './Shimmer.jsx'
import Window from './Window.jsx'

const PAD = 24
const rowsText = (n, estimated) => `${estimated ? 'about ' : ''}${n.toLocaleString('en-US')} ${n === 1 ? 'row' : 'rows'}`

// Tables as boxes joined by their links; a click opens the table's card.
function TableMap({ schema, found, onOpen }) {
  const layout = useMemo(() => layoutMap(schema.tables, found), [schema, found])
  const [hover, setHover] = useState(null)
  const width = layout.width + PAD * 2
  const height = layout.height + PAD * 2
  const centre = (name) => {
    const box = layout.boxes[name]
    return { x: box.x + PAD + BOX.width / 2, top: box.y + PAD, bottom: box.y + PAD + BOX.height }
  }
  const lit = (link) => hover && (link.from === hover || link.to === hover)
  return (
    <div className="overflow-auto rounded-xl border border-line bg-sunken/50">
      {/* Scales down to fit the window, but never below a readable size (phones scroll sideways). */}
      <svg
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`Map of ${schema.tables.length} tables and how they connect`}
        style={{ width: '100%', maxWidth: width, minWidth: Math.min(width, 520) }}
        className="mx-auto block h-auto"
      >
        {found.map((link) => {
          if (!layout.boxes[link.from] || !layout.boxes[link.to]) return null
          const child = centre(link.from)
          const parent = centre(link.to)
          const sameRow = layout.boxes[link.from].y === layout.boxes[link.to].y
          const [x1, y1, x2, y2] = sameRow
            ? [child.x, child.top, parent.x, parent.top]
            : [parent.x, parent.bottom, child.x, child.top]
          const bend = sameRow ? -40 : (y2 - y1) / 2
          const path = sameRow
            ? `M${x1},${y1} C${x1},${y1 + bend} ${x2},${y2 + bend} ${x2},${y2}`
            : `M${x1},${y1} C${x1},${y1 + bend} ${x2},${y2 - bend} ${x2},${y2}`
          return (
            <path
              key={`${link.from}.${link.column}`}
              d={path}
              fill="none"
              strokeWidth={lit(link) ? 2 : 1.4}
              strokeDasharray={link.inferred ? '5 4' : undefined}
              className={lit(link) ? 'stroke-accent' : 'stroke-faint'}
            />
          )
        })}
        {schema.tables.map((table) => {
          const box = layout.boxes[table.name]
          return (
            <g
              key={table.name}
              transform={`translate(${box.x + PAD},${box.y + PAD})`}
              role="button"
              tabIndex={0}
              aria-label={`${tableTitle(table.name)}: ${rowsText(table.rows, schema.rows_estimated)}. Open its details`}
              onClick={() => onOpen(table.name)}
              onKeyDown={(event) => (event.key === 'Enter' || event.key === ' ') && onOpen(table.name)}
              onMouseEnter={() => setHover(table.name)}
              onMouseLeave={() => setHover(null)}
              className="cursor-pointer outline-none"
            >
              <rect
                width={BOX.width}
                height={BOX.height}
                rx={12}
                strokeWidth={hover === table.name ? 2 : 1}
                className={`fill-surface ${hover === table.name ? 'stroke-accent' : 'stroke-line'}`}
              />
              <foreignObject x={0} y={0} width={BOX.width} height={BOX.height}>
                <div className="flex h-full flex-col justify-center px-3.5 text-left">
                  <p className="flex items-center gap-1.5 truncate text-sm font-medium text-fg">
                    <Icon name="table" className="size-3.5 shrink-0 text-faint" />
                    {tableTitle(table.name)}
                  </p>
                  <p className="text-xs text-muted">{rowsText(table.rows, schema.rows_estimated)}</p>
                  {table.description && <p className="truncate text-xs text-faint">{table.description}</p>}
                </div>
              </foreignObject>
            </g>
          )
        })}
      </svg>
    </div>
  )
}

function TypeBadge({ column }) {
  const type = friendlyType(column)
  return (
    <span className="rounded-md bg-sunken px-1.5 py-0.5 text-[11px] text-muted" title={column.type || undefined}>
      {type}
    </span>
  )
}

// One table in plain words: what a row is, how it connects, and its columns.
function TableCard({ table, schema, found, focused }) {
  const sentences = connections(table.name, found)
  const linkOf = new Map(found.filter((l) => l.from === table.name).map((l) => [l.column, l]))
  return (
    <section
      id={`schema-table-${table.name}`}
      aria-label={tableTitle(table.name)}
      className={`scroll-mt-4 rounded-xl border p-4 ${focused ? 'border-accent' : 'border-line'}`}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 className="flex items-center gap-2 font-medium">
          <Icon name="table" className="size-4 text-faint" />
          {tableTitle(table.name)}
          <span className="font-mono text-xs font-normal text-faint">{table.name}</span>
        </h3>
        <span className="text-xs text-muted">{rowsText(table.rows, schema.rows_estimated)}</span>
      </div>
      {table.description && <p className="mt-1 text-sm text-muted">{table.description}</p>}
      {sentences.length > 0 && (
        <ul className="mt-3 space-y-1 text-sm">
          {sentences.map((sentence) => (
            <li key={sentence} className="flex items-start gap-2">
              <Icon name="link" className="mt-0.5 size-3.5 shrink-0 text-accent" />
              {sentence}
            </li>
          ))}
        </ul>
      )}
      <ul className="mt-3 divide-y divide-line rounded-lg border border-line text-sm">
        {table.columns.map((column) => {
          const link = linkOf.get(column.name)
          return (
            <li key={column.name} className="flex flex-wrap items-start gap-x-3 gap-y-1 px-3 py-2">
              <span className="min-w-36 font-mono text-xs leading-5">{column.name}</span>
              <span className="flex items-center gap-1.5">
                <TypeBadge column={column} />
                {column.primary_key && (
                  <span className="rounded-md bg-accent/10 px-1.5 py-0.5 text-[11px] text-accent">Unique key</span>
                )}
                {link && (
                  <span className="text-[11px] text-muted">
                    → {tableTitle(link.to)}
                    {link.inferred ? ' (matched by name)' : ''}
                  </span>
                )}
              </span>
              {column.note && <span className="w-full text-xs text-muted">{column.note}</span>}
            </li>
          )
        })}
      </ul>
    </section>
  )
}

// The schema in a window like Settings: a map of the tables, a card per table, and definitions.
export default function SchemaWindow({ open, onClose, schema }) {
  const [tab, setTab] = useState('map')
  const [focused, setFocused] = useState(null)
  const found = useMemo(() => (schema ? links(schema) : []), [schema])
  useEffect(() => {
    if (!open) {
      setTab('map')
      setFocused(null)
    }
  }, [open])
  useEffect(() => {
    if (tab === 'tables' && focused) {
      document.getElementById(`schema-table-${focused}`)?.scrollIntoView?.({ block: 'start' })
    }
  }, [tab, focused])

  const tabs = [
    { id: 'map', label: 'Map', icon: 'map' },
    { id: 'tables', label: 'Tables', icon: 'table' },
    ...(schema?.glossary?.length ? [{ id: 'definitions', label: 'Definitions', icon: 'book' }] : []),
  ]
  const totalRows = schema?.tables.reduce((sum, t) => sum + t.rows, 0) ?? 0

  return (
    <Window open={open} onClose={onClose} title="Schema" closeLabel="Close schema" tabs={tabs} tab={tab} onTab={setTab}>
      {(active) =>
        !schema ? (
          // Shaped like the map: the summary line, then table boxes.
          <Loading label="Loading the schema" className="space-y-4">
            <Bar className="h-3.5 w-2/3" />
            <div className="grid gap-3 sm:grid-cols-3">
              {Array.from({ length: 6 }, (_, i) => (
                <Bar key={i} className="h-24 w-full rounded-lg" />
              ))}
            </div>
          </Loading>
        ) : (
          <>
            {active === 'map' && (
              <div className="qm-fade-in space-y-4">
                <p className="text-sm text-muted">
                  <span className="font-medium text-fg">{schema.name}</span>
                  {schema.description ? ` · ${schema.description}` : ''} · {schema.tables.length}{' '}
                  {schema.tables.length === 1 ? 'table' : 'tables'} · {rowsText(totalRows, schema.rows_estimated)}
                </p>
                <TableMap
                  schema={schema}
                  found={found}
                  onOpen={(name) => {
                    setFocused(name)
                    setTab('tables')
                  }}
                />
                <p className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted">
                  <span>Each box is a table; click one to see its columns.</span>
                  {found.length > 0 && <span>A line means rows in one table point to rows in another.</span>}
                  {found.some((l) => l.inferred) && <span>Dashed: matched by column name.</span>}
                </p>
              </div>
            )}
            {active === 'tables' && (
              <div className="space-y-4">
                {schema.tables.map((table) => (
                  <TableCard key={table.name} table={table} schema={schema} found={found} focused={focused === table.name} />
                ))}
              </div>
            )}
            {active === 'definitions' && (
              <div className="space-y-2">
                <p className="mb-4 text-sm text-muted">
                  What these words mean in this data. QueryMind uses them when it writes queries.
                </p>
                <dl className="divide-y divide-line rounded-xl border border-line">
                  {schema.glossary.map((entry) => (
                    <div key={entry.term} className="px-4 py-3">
                      <dt className="text-sm font-medium capitalize">{entry.term}</dt>
                      <dd className="mt-0.5 text-sm text-muted">{entry.definition}</dd>
                      {entry.aliases?.length > 0 && (
                        <dd className="mt-1 text-xs text-faint">Also called: {entry.aliases.join(', ')}</dd>
                      )}
                    </div>
                  ))}
                </dl>
              </div>
            )}
          </>
        )
      }
    </Window>
  )
}
