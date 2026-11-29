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

// One accent colour; further series use neutral greys so the chart stays quiet.
const COLORS = ['#2563eb', '#737373', '#a3a3a3']

export default function ResultChart({ chart, columns, rows }) {
  const data = chartRows(columns, rows)
  const Chart = chart.type === 'line' ? LineChart : BarChart
  return (
    <div className="h-56 w-full" role="img" aria-label={`${chart.type} chart of ${chart.y.join(', ')}`}>
      <ResponsiveContainer width="100%" height="100%">
        <Chart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }}>
          <CartesianGrid stroke="#f0f0f0" vertical={false} />
          <XAxis dataKey={chart.x} tick={{ fontSize: 12 }} tickLine={false} axisLine={false} />
          <YAxis
            tick={{ fontSize: 12 }}
            tickLine={false}
            axisLine={false}
            tickFormatter={formatValue}
            width={64}
          />
          <Tooltip formatter={formatValue} />
          {chart.y.map((key, i) =>
            chart.type === 'line' ? (
              <Line key={key} dataKey={key} stroke={COLORS[i]} strokeWidth={2} dot={false} />
            ) : (
              <Bar key={key} dataKey={key} fill={COLORS[i]} radius={[3, 3, 0, 0]} maxBarSize={56} />
            ),
          )}
        </Chart>
      </ResponsiveContainer>
    </div>
  )
}
