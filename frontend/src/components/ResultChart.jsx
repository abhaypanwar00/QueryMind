import { useRef } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  DefaultTooltipContent,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { axisFormatter, chartRows, columnFormatter, columnLabel, monthFormatter } from '../format.js'

// Colours come from the theme tokens, so the chart follows light and dark mode by itself. Series
// take them in this fixed order; a pie has at most eight slices, one colour each.
const SERIES = Array.from({ length: 8 }, (_, i) => `var(--color-series-${i + 1})`)
const TICK = { fontSize: 12, fill: 'var(--color-muted)' }

// Which colour is which: always shown, its text in the normal ink (the swatch carries the colour).
const LEGEND = {
  iconType: 'circle',
  iconSize: 9,
  itemSorter: null, // in the data's order, like the slices and bars (not alphabetical)
  wrapperStyle: { fontSize: 12, paddingTop: 8 },
  formatter: (value) => <span style={{ color: 'var(--color-fg)' }}>{value}</span>,
}

const TOOLTIP = {
  background: 'var(--color-surface)',
  border: '1px solid var(--color-line)',
  borderRadius: 8,
  fontSize: 12,
}

// A tooltip formatter that writes each value the way its column is written in the table.
function valueFormatter(chart, columns, rows, currency) {
  const formats = Object.fromEntries(
    chart.y.map((key) => [key, columnFormatter(rows.map((row) => row[columns.indexOf(key)]), key, currency)]),
  )
  return (value, _, item) => (formats[item?.dataKey] ?? formats[chart.y[0]])(value)
}

// Charts draw at once: Recharts' entry animation left the chart empty for 1 to 3 seconds after
// switching between table, line, bar and pie.
const STILL = { isAnimationActive: false }

// Parts of a whole: each slice its own colour, named in the legend.
function PieResult({ chart, data, onPick, format }) {
  const [measure] = chart.y
  return (
    <div className="h-72 w-full" role="img" aria-label={`pie chart of ${measure} by ${chart.x}`}>
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={data}
            dataKey={measure}
            nameKey={chart.x}
            {...STILL}
            innerRadius="45%"
            outerRadius="80%"
            stroke="var(--color-surface)"
            onClick={onPick ? (_, index, event) => onPick(index, event) : undefined}
            className={onPick ? 'cursor-pointer' : ''}
          >
            {data.map((row, i) => (
              <Cell key={row[chart.x]} fill={SERIES[i % SERIES.length]} />
            ))}
          </Pie>
          <Tooltip formatter={format} contentStyle={TOOLTIP} />
          <Legend {...LEGEND} />
        </PieChart>
      </ResponsiveContainer>
    </div>
  )
}

// `onPick(row, event)`, when given, is called with the row behind a clicked bar, slice or point.
// `currency` (an ISO code) is shown on money values.
export default function ResultChart({ chart, columns, rows, currency = null, onPick = null }) {
  // Months on the category axis are named ("Nov 2025"), every one of them shown.
  const months = monthFormatter(rows.map((row) => row[columns.indexOf(chart.x)]), chart.x)
  const data = chartRows(columns, rows).map((row) => (months ? { ...row, [chart.x]: months(row[chart.x]) } : row))
  // Months of one year read "Jan" to "Dec" on the axis (the tooltip keeps the year); months across
  // years are tilted once there are more than 6, so every label fits.
  const years = new Set(data.map((row) => String(row[chart.x]).split(' ')[1]))
  const oneYear = months && years.size === 1
  const crowded = months && !oneYear && data.length > 6
  const format = valueFormatter(chart, columns, rows, currency)
  const hovered = useRef(null) // the row the tooltip shows (the line point under the pointer)
  // Placed at the pointer: the chart's own click events come from its whole box.
  const pickAt = onPick
    ? (index, event) => rows[index] && onPick(rows[index], { clientX: event?.clientX, clientY: event?.clientY })
    : null
  if (chart.type === 'pie') return <PieResult chart={chart} data={data} onPick={pickAt} format={format} />
  const Chart = chart.type === 'line' ? LineChart : BarChart
  // A line has no shapes to click: a click picks the point the tooltip is showing. The tooltip is
  // told exactly which row it shows; the chart's click report is not reliable for this.
  const line = pickAt && chart.type === 'line'
  const tooltip = line
    ? (props) => {
        hovered.current = props.active ? (props.payload?.[0]?.payload ?? null) : null
        return <DefaultTooltipContent {...props} />
      }
    : undefined
  const pickPoint = line
    ? (_, event) => {
        const index = data.indexOf(hovered.current)
        if (index >= 0) pickAt(index, event)
      }
    : undefined
  return (
    <div className="h-72 w-full" role="img" aria-label={`${chart.type} chart of ${chart.y.join(', ')}`}>
      <ResponsiveContainer width="100%" height="100%">
        <Chart
          data={data}
          margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
          onClick={pickPoint}
          className={pickAt ? 'cursor-pointer' : ''}
        >
          <CartesianGrid stroke="var(--color-line)" vertical={false} />
          <XAxis
            dataKey={chart.x}
            tick={TICK}
            tickLine={false}
            axisLine={false}
            interval={months ? 0 : 'preserveEnd'}
            tickFormatter={oneYear ? (label) => String(label).split(' ')[0] : undefined}
            {...(crowded ? { angle: -40, textAnchor: 'end', height: 52 } : {})}
          />
          <YAxis tick={TICK} tickLine={false} axisLine={false} tickFormatter={axisFormatter(chart.y, currency, chart.y.map((key) => rows.map((row) => row[columns.indexOf(key)])))} width={64} />
          <Tooltip
            content={tooltip}
            formatter={format}
            cursor={{ fill: 'var(--color-sunken)' }}
            contentStyle={TOOLTIP}
          />
          <Legend {...LEGEND} />
          {chart.y.map((key, i) =>
            chart.type === 'line' ? (
              <Line key={key} dataKey={key} name={columnLabel(key)} stroke={SERIES[i]} strokeWidth={2} dot={false} {...STILL} />
            ) : (
              <Bar
                key={key}
                dataKey={key}
                name={columnLabel(key)}
                fill={SERIES[i]}
                {...STILL}
                radius={[4, 4, 0, 0]}
                maxBarSize={56}
                onClick={pickAt ? (_, index, event) => pickAt(index, event) : undefined}
              />
            ),
          )}
        </Chart>
      </ResponsiveContainer>
    </div>
  )
}
