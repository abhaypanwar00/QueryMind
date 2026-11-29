import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'

import { chartRows, formatValue } from '../format.js'

// Colours come from the theme tokens, so the chart follows light and dark mode by itself.
const SERIES = ['var(--color-accent)', 'var(--color-muted)', 'var(--color-faint)']
const TICK = { fontSize: 12, fill: 'var(--color-muted)' }

export default function ResultChart({ chart, columns, rows }) {
  const data = chartRows(columns, rows)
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
            contentStyle={{
              background: 'var(--color-surface)',
              border: '1px solid var(--color-line)',
              borderRadius: 8,
              fontSize: 12,
            }}
          />
          {chart.y.map((key, i) =>
            chart.type === 'line' ? (
              <Line key={key} dataKey={key} stroke={SERIES[i]} strokeWidth={2} dot={false} />
            ) : (
              <Bar key={key} dataKey={key} fill={SERIES[i]} radius={[3, 3, 0, 0]} maxBarSize={56} />
            ),
          )}
        </Chart>
      </ResponsiveContainer>
    </div>
  )
}
