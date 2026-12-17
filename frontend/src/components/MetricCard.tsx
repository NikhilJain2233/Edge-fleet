interface MetricCardProps {
  label: string
  value: string | number
  detail: string
  tone?: 'neutral' | 'green' | 'red' | 'cyan'
  icon: string
}

export function MetricCard({
  label,
  value,
  detail,
  tone = 'neutral',
  icon,
}: MetricCardProps) {
  return (
    <article className={`metric-card metric-${tone}`}>
      <div className="metric-heading">
        <span className="metric-label">{label}</span>
        <span className="metric-icon" aria-hidden="true">
          {icon}
        </span>
      </div>
      <div className="metric-value">{value}</div>
      <div className="metric-detail">{detail}</div>
    </article>
  )
}
