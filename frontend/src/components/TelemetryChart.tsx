import type { TelemetryReading } from '../types'

interface TelemetryChartProps {
  readings: TelemetryReading[]
}

const CHART_WIDTH = 640
const CHART_HEIGHT = 240
const PADDING = { top: 18, right: 16, bottom: 30, left: 54 }

function formatTick(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1)
}

function formatTime(value: string): string {
  return new Intl.DateTimeFormat(undefined, {
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(value))
}

export function TelemetryChart({ readings }: TelemetryChartProps) {
  if (readings.length === 0) {
    return (
      <div className="chart-empty">
        <span className="empty-glyph" aria-hidden="true">
          ◌
        </span>
        <p>No telemetry in this time range</p>
        <span>New readings will appear here when received.</span>
      </div>
    )
  }

  const ordered = [...readings].sort(
    (first, second) =>
      new Date(first.recorded_at).getTime() -
      new Date(second.recorded_at).getTime(),
  )
  const values = ordered.map((reading) => reading.distance)
  const minValue = Math.min(...values)
  const maxValue = Math.max(...values)
  const spread = maxValue - minValue || Math.max(maxValue * 0.1, 1)
  const domainMin = minValue - spread * 0.15
  const domainMax = maxValue + spread * 0.15
  const plotWidth = CHART_WIDTH - PADDING.left - PADDING.right
  const plotHeight = CHART_HEIGHT - PADDING.top - PADDING.bottom
  const firstTime = new Date(ordered[0].recorded_at).getTime()
  const lastTime = new Date(ordered[ordered.length - 1].recorded_at).getTime()
  const timeRange = lastTime - firstTime
  const points = ordered.map((reading, index) => {
    const timestamp = new Date(reading.recorded_at).getTime()
    const x =
      PADDING.left +
      (timeRange === 0
        ? plotWidth / 2
        : ((timestamp - firstTime) / timeRange) * plotWidth)
    const y =
      PADDING.top +
      ((domainMax - reading.distance) / (domainMax - domainMin)) * plotHeight
    return { x, y, reading, index }
  })
  const line = points.map(({ x, y }) => `${x},${y}`).join(' ')
  const unit =
    new Set(ordered.map((reading) => reading.unit)).size === 1
      ? ordered[0].unit
      : 'mixed units'
  const gridLines = [0, 1, 2, 3].map((step) => {
    const ratio = step / 3
    return {
      y: PADDING.top + ratio * plotHeight,
      value: domainMax - ratio * (domainMax - domainMin),
    }
  })

  return (
    <div className="chart-wrap">
      <div className="chart-unit">DISTANCE · {unit}</div>
      <svg
        className="telemetry-chart"
        viewBox={`0 0 ${CHART_WIDTH} ${CHART_HEIGHT}`}
        role="img"
        aria-label={`Distance over time chart with ${ordered.length} readings`}
      >
        {gridLines.map((gridLine) => (
          <g key={gridLine.y}>
            <line
              x1={PADDING.left}
              x2={CHART_WIDTH - PADDING.right}
              y1={gridLine.y}
              y2={gridLine.y}
              className="chart-grid"
            />
            <text x={PADDING.left - 10} y={gridLine.y + 4} textAnchor="end">
              {formatTick(gridLine.value)}
            </text>
          </g>
        ))}
        <polyline points={line} className="chart-line" />
        {points.map(({ x, y, reading, index }) => (
          <circle
            key={reading.id}
            cx={x}
            cy={y}
            r={points.length > 24 ? 2.5 : 4}
            className="chart-point"
          >
            <title>
              {`${formatTime(reading.recorded_at)} · ${reading.distance} ${reading.unit} · reading ${index + 1}`}
            </title>
          </circle>
        ))}
        <text
          x={PADDING.left}
          y={CHART_HEIGHT - 7}
          textAnchor="start"
          className="chart-time"
        >
          {formatTime(ordered[0].recorded_at)}
        </text>
        <text
          x={CHART_WIDTH - PADDING.right}
          y={CHART_HEIGHT - 7}
          textAnchor="end"
          className="chart-time"
        >
          {formatTime(ordered[ordered.length - 1].recorded_at)}
        </text>
      </svg>
    </div>
  )
}
