import type { Repair } from '../../api/client'

interface ValidationBadgesProps {
  validation: Repair['validation']
}

function Badge({ label, ok }: { label: string; ok: boolean | null }) {
  const color = ok === null ? '#c9c3d6' : ok ? '#86efac' : '#fca5a5'
  return (
    <span className="inline-block rounded px-2 py-0.5 text-xs" style={{ color, border: `1px solid ${color}55` }}>
      {label}
    </span>
  )
}

export default function ValidationBadges({ validation }: ValidationBadgesProps) {
  return (
    <span className="flex flex-wrap gap-1" aria-label="Validation results">
      <Badge label={`Syntax: ${validation.syntax}`} ok={validation.syntax === 'passed'} />
      <Badge label={`Structure: ${validation.structural}`} ok={validation.structural === 'passed'} />
      <Badge label="Runtime: not verified" ok={null} />
    </span>
  )
}
