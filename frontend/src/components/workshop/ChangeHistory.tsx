import type { HistoryItem } from '../../api/client'
import { formatUtc } from './repairRules'

interface ChangeHistoryProps {
  history: HistoryItem[]
}

const LABELS: Record<HistoryItem['decision'], string> = {
  accepted: 'Accepted',
  rejected: 'Rejected',
  rolled_back: 'Rolled back',
  stale: 'Marked stale',
}

export default function ChangeHistory({ history }: ChangeHistoryProps) {
  if (history.length === 0) return <p className="text-sm opacity-70">No decisions yet. Accepted, rejected and rolled back repairs appear here.</p>
  return (
    <ol className="space-y-2" aria-label="Change history">
      {history.map((item, index) => (
        <li key={`${item.repair_id}-${item.at}-${index}`} className="rounded-md p-2 text-sm" style={{ border: '1px solid #2a2a3a' }}>
          <div className="flex flex-wrap items-baseline justify-between gap-x-3">
            <span className="font-medium">{LABELS[item.decision] ?? item.decision}</span>
            <time dateTime={item.at} className="text-xs opacity-70">{formatUtc(item.at)}</time>
          </div>
          <p className="mono break-all text-xs opacity-80">{item.file} · {item.kind.replace(/_/g, ' ')}{item.apply_seq !== null ? ` · #${item.apply_seq}` : ''}</p>
        </li>
      ))}
    </ol>
  )
}
