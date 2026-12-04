import type { Repair } from '../../api/client'

/** Repairs that may change behaviour, or are high risk, need an explicit confirmation before accept. */
export const needsConfirmation = (repair: Repair): boolean =>
  repair.behaviour_impact === 'potentially_changing' || repair.risk === 'high'

/** Format an ISO timestamp as `YYYY-MM-DD HH:MM:SS UTC`; unparseable input is shown as received. */
export function formatUtc(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return `${date.toISOString().slice(0, 19).replace('T', ' ')} UTC`
}
