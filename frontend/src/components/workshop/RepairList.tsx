import { useState } from 'react'
import type { Repair, RepairStatus } from '../../api/client'
import RiskBadge from './RiskBadge'
import ValidationBadges from './ValidationBadges'
import { needsConfirmation } from './repairRules'

interface RepairListProps {
  repairs: Repair[]
  fileFilter: string | null
  selectedId: string | null
  busyId: string | null
  disabled: boolean
  regenerating: boolean
  onSelect: (repair: Repair) => void
  onAccept: (repair: Repair) => void
  onReject: (repair: Repair) => void
  onRollback: (repair: Repair) => void
  onRegenerateStale: () => void
}

const STATUS_LABELS: Record<RepairStatus, string> = {
  proposed: 'Proposed',
  accepted: 'Accepted',
  rejected: 'Rejected',
  stale: 'Stale',
  rolled_back: 'Rolled back',
}


function ProgressIndicator({ repairs }: { repairs: Repair[] }) {
  const accepted = repairs.filter(r => r.status === 'accepted').length
  const rejected = repairs.filter(r => r.status === 'rejected').length
  const total = repairs.length
  const decided = accepted + rejected
  return (
    <div className="mb-3">
      <div
        role="progressbar"
        aria-label={`Repair review progress: ${accepted} accepted, ${rejected} rejected, ${total} total`}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={decided}
        className="h-2 w-full overflow-hidden rounded"
        style={{ backgroundColor: '#1e1e30' }}
      >
        <div className="h-full" style={{ width: total ? `${(decided / total) * 100}%` : '0%', backgroundColor: 'var(--color-accent)' }} />
      </div>
      <p className="mt-1 text-xs opacity-80">{accepted} accepted · {rejected} rejected · {total} total</p>
    </div>
  )
}

function RepairCard(props: { repair: Repair } & Omit<RepairListProps, 'repairs' | 'fileFilter' | 'regenerating' | 'onRegenerateStale'>) {
  const { repair, selectedId, busyId, disabled } = props
  const busy = busyId === repair.id
  const locked = disabled || busyId !== null
  const btn = 'rounded-md px-3 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-40'
  return (
    <li className="rounded-lg p-3" style={{ backgroundColor: 'var(--color-surface)', border: `1px solid ${selectedId === repair.id ? 'var(--color-accent)' : '#2a2a3a'}` }}>
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className="mono min-w-0 break-all text-sm">{repair.file}{repair.line ? `:${repair.line}` : ''}</span>
        <span className="rounded px-2 py-0.5 text-xs" style={{ backgroundColor: '#1e1e30' }}>{repair.kind.replace(/_/g, ' ')}</span>
        <RiskBadge risk={repair.risk} />
        <span className="rounded px-2 py-0.5 text-xs" style={{ border: '1px solid #3a3a52' }}>Status: {STATUS_LABELS[repair.status]}</span>
      </div>
      <p className="mb-1 text-sm">{repair.explanation}</p>
      <p className="mb-2 text-xs opacity-70">Expected benefit: {repair.expected_benefit}</p>
      {repair.documentation_stub && (
        <p className="mb-2 text-xs" style={{ color: '#fcd34d' }}>
          Documentation stub. Counts docstring presence, not documentation quality.
        </p>
      )}
      {repair.status === 'stale' && (
        <p className="mb-2 text-xs" style={{ color: '#fcd34d' }}>Stale: the file changed after this repair was proposed. It cannot be accepted.</p>
      )}
      <div className="mb-3"><ValidationBadges validation={repair.validation} /></div>
      <div className="flex flex-wrap gap-2">
        <button type="button" className={btn} style={{ border: '1px solid #3a3a52' }} onClick={() => props.onSelect(repair)} aria-pressed={selectedId === repair.id}>
          View diff
        </button>
        {repair.status === 'proposed' && (
          <>
            <button type="button" className={`${btn} text-white`} style={{ backgroundColor: 'var(--color-accent)' }} disabled={locked} onClick={() => props.onAccept(repair)}>
              {busy ? 'Working…' : needsConfirmation(repair) ? 'Review and accept' : 'Accept'}
            </button>
            <button type="button" className={btn} style={{ border: '1px solid #3a3a52' }} disabled={locked} onClick={() => props.onReject(repair)}>Reject</button>
          </>
        )}
        {repair.status === 'accepted' && (
          <button type="button" className={btn} style={{ border: '1px solid #3a3a52' }} disabled={locked} onClick={() => props.onRollback(repair)}>
            {busy ? 'Working…' : 'Roll back'}
          </button>
        )}
      </div>
    </li>
  )
}

export default function RepairList({ repairs, fileFilter, regenerating, onRegenerateStale, ...rest }: RepairListProps) {
  const [statusFilter, setStatusFilter] = useState<RepairStatus | 'all'>('all')
  const visible = repairs.filter(r => (statusFilter === 'all' || r.status === statusFilter) && (!fileFilter || r.file === fileFilter))
  const staleCount = repairs.filter(r => r.status === 'stale').length
  return (
    <div>
      <ProgressIndicator repairs={repairs} />
      <p className="mb-3 rounded-md p-2 text-xs" style={{ backgroundColor: 'rgba(139,92,246,0.1)', border: '1px solid rgba(139,92,246,0.3)' }}>
        Heuristic repairs do not guarantee preserved runtime behaviour
      </p>
      <div className="mb-3 flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-2">
          Status
          <select
            value={statusFilter}
            onChange={event => setStatusFilter(event.target.value as RepairStatus | 'all')}
            className="rounded-md px-2 py-1"
            style={{ backgroundColor: 'var(--color-surface)', border: '1px solid #3a3a52' }}
          >
            <option value="all">All</option>
            {(Object.keys(STATUS_LABELS) as RepairStatus[]).map(s => <option key={s} value={s}>{STATUS_LABELS[s]}</option>)}
          </select>
        </label>
        {fileFilter && <span className="mono min-w-0 break-all text-xs opacity-80">File: {fileFilter}</span>}
      </div>
      {staleCount > 0 && (
        <div className="mb-3 flex flex-wrap items-center gap-3 rounded-md p-2 text-sm" style={{ border: '1px solid rgba(245,158,11,0.4)' }}>
          <span>{staleCount} stale {staleCount === 1 ? 'repair' : 'repairs'}</span>
          <button
            type="button"
            onClick={onRegenerateStale}
            disabled={regenerating || rest.disabled || rest.busyId !== null}
            className="rounded-md px-3 py-1.5 text-sm font-medium disabled:cursor-not-allowed disabled:opacity-40"
            style={{ border: '1px solid #3a3a52' }}
          >
            {regenerating ? 'Regenerating…' : 'Regenerate stale repairs'}
          </button>
        </div>
      )}
      {visible.length === 0
        ? <p className="text-sm opacity-70">No repairs match the current filters.</p>
        : <ul role="list" className="space-y-3">{visible.map(repair => <RepairCard key={repair.id} repair={repair} {...rest} />)}</ul>}
    </div>
  )
}
