import type { RepairRisk } from '../../api/client'

interface RiskBadgeProps {
  risk: RepairRisk
}

const COLORS: Record<RepairRisk, { fg: string; bg: string }> = {
  low: { fg: '#86efac', bg: 'rgba(34,197,94,0.15)' },
  medium: { fg: '#fcd34d', bg: 'rgba(245,158,11,0.15)' },
  high: { fg: '#fca5a5', bg: 'rgba(239,68,68,0.18)' },
}

export default function RiskBadge({ risk }: RiskBadgeProps) {
  const color = COLORS[risk]
  return (
    <span className="inline-block rounded px-2 py-0.5 text-xs font-medium" style={{ color: color.fg, backgroundColor: color.bg }}>
      Risk: {risk}
    </span>
  )
}
