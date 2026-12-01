import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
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
function PieResult({ chart, data }) {
  const [measure] = chart.y
  return (
    <div className="h-72 w-full" role="img" aria-label={`pie chart of ${measure} by ${chart.x}`}>
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie data={data} dataKey={measure} nameKey={chart.x} innerRadius="45%" outerRadius="80%" stroke="var(--color-surface)">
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

export default function ResultChart({ chart, columns, rows }) {
  const data = chartRows(columns, rows)
  if (chart.type === 'pie') return <PieResult chart={chart} data={data} />
  const Chart = chart.type === 'line' ? LineChart : BarChart
  return (
    <div className="h-72 w-full" role="img" aria-label={`${chart.type} chart of ${chart.y.join(', ')}`}>
      <ResponsiveContainer width="100%" height="100%">
        <Chart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="var(--color-line)" vertical={false} />
          <XAxis dataKey={chart.x} tick={TICK} tickLine={false} axisLine={false} />
          <YAxis tick={TICK} tickLine={false} axisLine={false} tickFormatter={formatValue} width={64} />
          <Tooltip
            formatter={formatValue}
            cursor={{ fill: 'var(--color-sunken)' }}
            contentStyle={TOOLTIP}
          />
          {chart.y.map((key, i) =>
            chart.type === 'line' ? (
              <Line key={key} dataKey={key} name={columnLabel(key)} stroke={SERIES[i]} strokeWidth={2} dot={false} />
            ) : (
              <Bar key={key} dataKey={key} name={columnLabel(key)} fill={SERIES[i]} radius={[3, 3, 0, 0]} maxBarSize={56} />
            ),
          )}
        </Chart>
      </ResponsiveContainer>
    </div>
  )
}
