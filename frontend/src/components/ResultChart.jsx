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

import { chartRows, columnLabel, formatValue } from '../format.js'

// Colours come from the theme tokens, so the chart follows light and dark mode by itself.
const SERIES = ['var(--color-accent)', 'var(--color-muted)', 'var(--color-faint)']
const TICK = { fontSize: 12, fill: 'var(--color-muted)' }

const TOOLTIP = {
  background: 'var(--color-surface)',
  border: '1px solid var(--color-line)',
  borderRadius: 8,
  fontSize: 12,
}

// Parts of a whole, in shades of the accent colour (the minimal palette has one strong colour).
function PieResult({ chart, data, onPick }) {
  const [measure] = chart.y
  return (
    <div className="h-72 w-full" role="img" aria-label={`pie chart of ${measure} by ${chart.x}`}>
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={data}
            dataKey={measure}
            nameKey={chart.x}
            innerRadius="45%"
            outerRadius="80%"
            stroke="var(--color-surface)"
            onClick={onPick ? (_, index, event) => onPick(index, event) : undefined}
            className={onPick ? 'cursor-pointer' : ''}
          >
            {data.map((row, i) => (
              <Cell key={row[chart.x]} fill="var(--color-accent)" fillOpacity={1 - i * (0.75 / Math.max(data.length, 1))} />
            ))}
          </Pie>
          <Tooltip formatter={formatValue} contentStyle={TOOLTIP} />
          <Legend iconType="circle" wrapperStyle={{ fontSize: 12 }} />
        </PieChart>
      </ResponsiveContainer>
    </div>
  )
}

// `onPick(row, event)`, when given, is called with the row behind a clicked bar, slice or point.
export default function ResultChart({ chart, columns, rows, onPick = null }) {
  const data = chartRows(columns, rows)
  const hovered = useRef(null) // the row the tooltip shows (the line point under the pointer)
  // Placed at the pointer: the chart's own click events come from its whole box.
  const pickAt = onPick
    ? (index, event) => rows[index] && onPick(rows[index], { clientX: event?.clientX, clientY: event?.clientY })
    : null
  if (chart.type === 'pie') return <PieResult chart={chart} data={data} onPick={pickAt} />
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
          <XAxis dataKey={chart.x} tick={TICK} tickLine={false} axisLine={false} />
          <YAxis tick={TICK} tickLine={false} axisLine={false} tickFormatter={formatValue} width={64} />
          <Tooltip
            content={tooltip}
            formatter={formatValue}
            cursor={{ fill: 'var(--color-sunken)' }}
            contentStyle={TOOLTIP}
          />
          {chart.y.map((key, i) =>
            chart.type === 'line' ? (
              <Line key={key} dataKey={key} name={columnLabel(key)} stroke={SERIES[i]} strokeWidth={2} dot={false} />
            ) : (
              <Bar
                key={key}
                dataKey={key}
                name={columnLabel(key)}
                fill={SERIES[i]}
                radius={[3, 3, 0, 0]}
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
